import uuid
from fastapi import FastAPI, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from .db import get_db, init_db, SessionLocal
from . import registry as reg
from .schemas import AgentCreate, AgentUpdate, StatusChange, CapabilityIn, AgentTransition, agent_to_out
from .adapters import ManualHandoffAdapter, MockAPIAdapter
from .principal_auth import require_principal
from .handoff_store import DBHandoffStore

app = FastAPI(title="AMOS / Relay Hub", version="0.1.0")

# Validation errors must never echo submitted input back: a rejected
# secret_ref (i.e. a plaintext credential someone tried to store) would
# otherwise leak into the API response. Strip `input` and `ctx`.
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request, exc):
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})

from .audit_outbox import AuditUnavailable

@app.exception_handler(AuditUnavailable)
async def _audit_unavailable_handler(request, exc):
    return JSONResponse(status_code=503, content={"detail": {"code": "audit_unavailable"}})

# FRR-R1-1: transient DB lock contention (SQLite busy / PG lock
# timeout) anywhere in a request (auth, lease, commit) is a retryable
# 503, never a bare 500 with an empty body.
from sqlalchemy.exc import OperationalError

@app.exception_handler(OperationalError)
async def _db_operational_handler(request, exc):
    return JSONResponse(status_code=503, content={"detail": {"code": "database_unavailable"}})

@app.on_event("startup")
def _startup():
    init_db()
    # P0-C1 startup gate: cluster G consistency + pool budget (fail-fast)
    from .db import engine as _eng
    from .rate_limit import ensure_config, assert_pool_budget
    _db = SessionLocal()
    try:
        ensure_config(_db)
    finally:
        _db.close()
    pool = _eng.pool
    assert_pool_budget(pool_size=getattr(pool, "size", lambda: 20)(),
                       max_overflow=getattr(pool, "_max_overflow", 10))
    from .audit_outbox import start_background_deliverer
    start_background_deliverer()

def trace():
    return uuid.uuid4().hex

# Public health endpoints only. Every business endpoint below requires
# Depends(require_admin) — see app/auth.py. The token is never logged
# and never appears in any response body.
@app.get("/health")
def health(): return {"status": "ok", "trace_id": trace()}

@app.get("/ready")
def ready(db: Session = Depends(get_db)):
    db.execute(__import__("sqlalchemy").text("SELECT 1"))
    return {"status": "ready", "trace_id": trace()}

def _err(e):
    if isinstance(e, HTTPException): raise e
    if isinstance(e, reg.RegistryConflict):
        raise HTTPException(409, {"code": "registry_conflict",
                                  "current_revision": e.current_revision,
                                  "current_status": e.current_status})
    raise HTTPException(status_code=400, detail=str(e))

AUTH = Depends(require_principal(["admin"], ["admin:tasks:read"]))
AUTH_TW = Depends(require_principal(["admin"], ["admin:tasks:write"]))
AUTH_TE = Depends(require_principal(["admin"], ["admin:tasks:execute"]))
AUTH_AW = Depends(require_principal(["admin"], ["admin:artifacts:write"]))
AUTH_CO = Depends(require_principal(["admin"], ["admin:coordinator:execute"]))
AUTH_AD = Depends(require_principal(["admin"], ["admin:adapters:submit"]))
AUTH_AGENTS = Depends(require_principal(["admin"], ["agents:write"]))
AUTH_AGENTS_R = Depends(require_principal(["admin"], ["agents:read"]))
AUTH_AUDIT = Depends(require_principal(["admin"], ["admin:audit:read"]))
from .p0b_api import router as _p0b_router
app.include_router(_p0b_router)
from .p0c_api import router as _p0c_router
app.include_router(_p0c_router)
from .p0c_artifacts import router as _p0c_art_router, UploadAuthMiddleware
app.include_router(_p0c_art_router)
app.add_middleware(UploadAuthMiddleware)

@app.post("/agents", status_code=201, dependencies=[AUTH_AGENTS])
def create_agent(body: AgentCreate, db: Session = Depends(get_db)):
    try:
        a = reg.register_agent(db, body.model_dump())
        return agent_to_out(a)
    except Exception as e: _err(e)

@app.get("/agents", dependencies=[AUTH_AGENTS_R])
def list_agents(status: str | None = Query(default=None), db: Session = Depends(get_db)):
    return [agent_to_out(a) for a in reg.list_agents(db, status)]

@app.get("/agents/{agent_id}", dependencies=[AUTH_AGENTS_R])
def get_agent(agent_id: str, db: Session = Depends(get_db)):
    a = reg.get_agent(db, agent_id)
    if not a: raise HTTPException(404, "agent not found")
    return agent_to_out(a)

@app.patch("/agents/{agent_id}", dependencies=[AUTH_AGENTS])
def patch_agent(agent_id: str, body: AgentUpdate, db: Session = Depends(get_db)):
    try: return agent_to_out(reg.update_agent(db, agent_id, body.model_dump(exclude_unset=True)))
    except Exception as e: _err(e)

@app.post("/agents/{agent_id}/disable", dependencies=[AUTH_AGENTS])
def disable(agent_id: str, db: Session = Depends(get_db)):
    try: return agent_to_out(reg.disable_agent(db, agent_id))
    except Exception as e: _err(e)

@app.post("/agents/{agent_id}/revoke", dependencies=[AUTH_AGENTS])
def revoke(agent_id: str, db: Session = Depends(get_db)):
    try: return agent_to_out(reg.revoke_agent(db, agent_id))
    except Exception as e: _err(e)

@app.post("/agents/{agent_id}/status", dependencies=[AUTH_AGENTS])
def change_status(agent_id: str, body: StatusChange, db: Session = Depends(get_db)):
    try: return agent_to_out(reg.set_status(db, agent_id, body.status, expected_revision=body.expected_revision))
    except Exception as e: _err(e)

@app.put("/agents/{agent_id}/capabilities", dependencies=[AUTH_AGENTS])
def put_caps(agent_id: str, caps: list[CapabilityIn], expected_revision: int | None = Query(default=None), db: Session = Depends(get_db)):
    try: return agent_to_out(reg.replace_capabilities(db, agent_id, [c.model_dump() for c in caps], expected_revision=expected_revision))
    except Exception as e: _err(e)

@app.post("/agents/{agent_id}/transition", dependencies=[AUTH_AGENTS])
def transition(agent_id: str, body: AgentTransition, db: Session = Depends(get_db)):
    """Atomic CAS registry transition: status+capabilities in one
    transaction conditional on expected revision/status. 409 on
    conflict with current revision/status for client reconcile."""
    try:
        a = reg.transition_agent(db, agent_id, body.expected_revision,
                                 body.expected_status, body.status,
                                 [c.model_dump() for c in body.capabilities])
        return agent_to_out(a)
    except reg.RegistryConflict as e:
        raise HTTPException(409, {"code": "registry_conflict",
                                  "current_revision": e.current_revision,
                                  "current_status": e.current_status})
    except Exception as e: _err(e)

# --- Adapter endpoints (Milestone 1 scope: manual + mock only, no real accounts) ---
# Manual handoffs are persisted in the manual_handoffs DB table via
# DBHandoffStore — a new adapter instance / app restart still sees them.
_manual = ManualHandoffAdapter("manual", store=DBHandoffStore(SessionLocal))
_mock = MockAPIAdapter("mock-agent")

@app.get("/adapters/manual/capabilities", dependencies=[AUTH])
def manual_caps(): return _manual.discover_capabilities()

@app.post("/adapters/manual/submit", dependencies=[AUTH_AD])
def manual_submit(task: dict):
    r = _manual.submit(task); return {"provider_ref": r.provider_ref, "status": r.status, **r.detail}

@app.get("/adapters/manual/status/{ref}", dependencies=[AUTH])
def manual_status(ref: str): return _manual.get_status(ref)

@app.post("/adapters/manual/result/{ref}", dependencies=[AUTH_AD])
def manual_result(ref: str, result: dict):
    try: return _manual.provide_result(ref, result)
    except KeyError: raise HTTPException(404, "handoff not found")
    except Exception as e: raise HTTPException(status_code=422, detail=f"invalid result envelope: {e}")

@app.get("/adapters/manual/result/{ref}", dependencies=[AUTH])
def manual_collect(ref: str): return _manual.collect_result(ref)

@app.post("/adapters/manual/cancel/{ref}", dependencies=[AUTH_AD])
def manual_cancel(ref: str): return _manual.cancel(ref)

@app.post("/adapters/mock/submit", dependencies=[AUTH_AD])
def mock_submit(task: dict):
    r = _mock.submit(task); return {"provider_ref": r.provider_ref, "status": r.status}

@app.get("/adapters/mock/status/{ref}", dependencies=[AUTH])
def mock_status(ref: str): return _mock.get_status(ref)

@app.get("/adapters/mock/result/{ref}", dependencies=[AUTH])
def mock_result(ref: str): return _mock.collect_result(ref)

@app.post("/adapters/mock/cancel/{ref}", dependencies=[AUTH_AD])
def mock_cancel(ref: str): return _mock.cancel(ref)

# --- Task / artifact / coordinator endpoints (full project) ---
# Everything below goes through the TaskService state machine; the API
# layer never writes task status directly.
from fastapi import UploadFile, File
from fastapi.responses import HTMLResponse, Response
from .models import Task as TaskModel, TaskEvent, Artifact as ArtifactModel, AuditLog
from .tasks import TaskService, TaskNotFound
from .coordinator import Coordinator, BLOCKED_AGENTS
from .artifacts import ArtifactService
from .task_state import is_terminal

def _svc(db): return TaskService(db)
def _art(db): return ArtifactService(db)

def _task_out(t: TaskModel):
    return {"id": t.task_id, "parent_task_id": t.parent_task_id, "title": t.title,
            "objective": t.objective, "requester": t.requester, "status": t.status,
            "agent_id": t.agent_id, "required_agents": t.required_agents or [],
            "plan": t.plan, "provider_ref": t.provider_ref, "result": t.result,
            "error": t.error, "terminal": is_terminal(t.status),
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            "completed_at": t.completed_at.isoformat() if t.completed_at else None}

@app.post("/tasks", status_code=201, dependencies=[AUTH_TW])
def create_task(body: dict, db: Session = Depends(get_db)):
    try:
        t = _svc(db).create(body.get("objective", ""), title=body.get("title") or "",
                            requester=body.get("requester", "user"),
                            agent_id=body.get("agent_id"), parent_task_id=body.get("parent_task_id"),
                            required_agents=body.get("required_agents"),
                            idempotency_key=body.get("idempotency_key"), payload=body.get("payload"))
        if t.agent_id:
            # Wake the worker (issue 7). The DB row is committed already;
            # if the queue is unavailable the task is NOT lost — the
            # worker requeues dispatchable tasks on startup.
            from .queue import get_queue
            try:
                get_queue().enqueue(t.task_id)
                _svc(db).note_event(t.task_id, "enqueued", {"via": "api.create_task"})
            except Exception as e:
                _svc(db).note_event(t.task_id, "enqueue_failed", {"error": type(e).__name__})
        return _task_out(t)
    except Exception as e: _err(e)

@app.get("/tasks", dependencies=[AUTH])
def list_tasks(status: str | None = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(TaskModel)
    if status: q = q.filter_by(status=status)
    return [_task_out(t) for t in q.order_by(TaskModel.created_at.desc()).limit(200).all()]

@app.get("/tasks/{task_id}", dependencies=[AUTH])
def get_task(task_id: str, db: Session = Depends(get_db)):
    t = db.get(TaskModel, task_id)
    if not t: raise HTTPException(404, "task not found")
    return _task_out(t)

@app.get("/tasks/{task_id}/events", dependencies=[AUTH])
def task_events(task_id: str, db: Session = Depends(get_db)):
    rows = db.query(TaskEvent).filter_by(task_id=task_id).order_by(TaskEvent.created_at).all()
    return [{"event_type": r.event_type, "detail": r.detail,
             "at": r.created_at.isoformat() if r.created_at else None} for r in rows]

@app.get("/tasks/{task_id}/result", dependencies=[AUTH])
def task_result(task_id: str, db: Session = Depends(get_db)):
    t = db.get(TaskModel, task_id)
    if not t: raise HTTPException(404, "task not found")
    return {"task_id": t.task_id, "status": t.status, "result": t.result, "error": t.error}

def _drive(task_id: str, db: Session, action: str):
    svc = _svc(db)
    owner = "api"
    try:
        token = svc.acquire_lease(task_id, owner)
        try:
            t = getattr(svc, action)(task_id, owner, token)
        finally:
            svc.release_lease(task_id, owner, token)
        return _task_out(t)
    except TaskNotFound:
        raise HTTPException(404, "task not found")
    except Exception as e: _err(e)

@app.post("/tasks/{task_id}/dispatch", dependencies=[AUTH_TE])
def task_dispatch(task_id: str, db: Session = Depends(get_db)): return _drive(task_id, db, "dispatch")

@app.post("/tasks/{task_id}/poll", dependencies=[AUTH_TE])
def task_poll(task_id: str, db: Session = Depends(get_db)): return _drive(task_id, db, "poll")

@app.post("/tasks/{task_id}/collect", dependencies=[AUTH_TE])
def task_collect(task_id: str, db: Session = Depends(get_db)): return _drive(task_id, db, "collect")

@app.post("/tasks/{task_id}/cancel", dependencies=[AUTH_TW])
def task_cancel(task_id: str, db: Session = Depends(get_db)): return _drive(task_id, db, "cancel")

@app.post("/tasks/{task_id}/continue", dependencies=[AUTH_TE])
def task_continue(task_id: str, body: dict, db: Session = Depends(get_db)):
    svc = _svc(db)
    owner = "api"
    try:
        token = svc.acquire_lease(task_id, owner)
        try:
            t = svc.continue_task(task_id, body.get("input"), owner, token)
        finally:
            svc.release_lease(task_id, owner, token)
        return _task_out(t)
    except TaskNotFound:
        raise HTTPException(404, "task not found")
    except Exception as e: _err(e)

@app.post("/artifacts", status_code=201, dependencies=[AUTH_AW])
async def upload_artifact(file: UploadFile = File(...), task_id: str | None = None,
                          agent_id: str | None = None, db: Session = Depends(get_db)):
    data = await file.read()
    a = _art(db).register_bytes(data, file.filename or "upload", file.content_type,
                                task_id=task_id, agent_id=agent_id)
    return {"id": a.artifact_id, "filename": a.filename, "sha256": a.sha256, "size_bytes": a.size_bytes,
            "verification_status": a.verification_status}

@app.post("/artifacts/discovered", status_code=201, dependencies=[AUTH_AW])
def register_discovered(body: dict, db: Session = Depends(get_db)):
    a = _art(db).register_discovered(body.get("filename", ""), body.get("media_type"),
                                     task_id=body.get("task_id"), agent_id=body.get("agent_id"),
                                     source=body.get("source", "api"))
    return {"id": a.artifact_id, "filename": a.filename, "sha256": None,
            "verification_status": a.verification_status}

@app.get("/artifacts", dependencies=[AUTH])
def list_artifacts(task_id: str | None = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(ArtifactModel)
    if task_id: q = q.filter_by(task_id=task_id)
    return [{"id": a.artifact_id, "task_id": a.task_id, "agent_id": a.agent_id, "filename": a.filename,
             "media_type": a.media_type, "sha256": a.sha256, "size_bytes": a.size_bytes,
             "verification_status": a.verification_status, "source": a.source}
            for a in q.order_by(ArtifactModel.created_at.desc()).limit(200).all()]

@app.get("/artifacts/{artifact_id}/download", dependencies=[AUTH])
def download_artifact(artifact_id: str, db: Session = Depends(get_db)):
    a = db.get(ArtifactModel, artifact_id)
    if not a: raise HTTPException(404, "artifact not found")
    try:
        data = _art(db).read_bytes(a.artifact_id)
    except Exception:
        raise HTTPException(409, "artifact content is not stored (discovered only)")
    return Response(content=data, media_type=a.media_type or "application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{a.filename}"'})

@app.post("/artifacts/{artifact_id}/verify", dependencies=[AUTH_AW])
def verify_artifact(artifact_id: str, db: Session = Depends(get_db)):
    a = db.get(ArtifactModel, artifact_id)
    if not a: raise HTTPException(404, "artifact not found")
    try:
        a = _art(db).verify(a.artifact_id)
        return {"id": a.artifact_id, "verification_status": a.verification_status}
    except Exception as e: _err(e)

@app.post("/coordinator/plan", status_code=201, dependencies=[AUTH_CO])
def coordinator_plan(body: dict, db: Session = Depends(get_db)):
    return Coordinator(db).plan(body.get("objective", ""), body.get("required_agents"),
                                requester=body.get("requester", "user"))

@app.post("/coordinator/run/{parent_task_id}", dependencies=[AUTH_CO])
def coordinator_run(parent_task_id: str, db: Session = Depends(get_db)):
    try:
        return Coordinator(db).run(parent_task_id)
    except TaskNotFound:
        raise HTTPException(404, "task not found")
    except Exception as e: _err(e)

@app.get("/coordinator/blocked", dependencies=[AUTH])
def coordinator_blocked():
    return {"blocked_agents": BLOCKED_AGENTS}

@app.get("/audit", dependencies=[AUTH_AUDIT])
def list_audit(agent_id: str | None = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(AuditLog)
    if agent_id: q = q.filter_by(agent_id=agent_id)
    return [{"id": r.id, "agent_id": r.agent_id, "action": r.action, "actor": r.actor,
             "detail": r.detail, "at": r.created_at.isoformat() if r.created_at else None}
            for r in q.order_by(AuditLog.created_at.desc()).limit(200).all()]

@app.get("/admin", response_class=HTMLResponse)
def admin_ui():
    from pathlib import Path
    html = Path(__file__).parent / "static" / "admin.html"
    return HTMLResponse(html.read_text() if html.exists() else "<h1>AMOS admin</h1><p>UI file missing.</p>")
