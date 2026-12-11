"""P0-B identity + object-level authorization API (non-production).
Identity always from server auth context; request-body owner/requester ignored.
External status via mapping function (no column/view)."""
import hashlib, json, os, secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
from .db import get_db
from .models import Artifact, AuditLog, Credential, Principal, Task, TaskEvent
from .principal_auth import PrincipalContext, issue_credential, require_principal
from .audit_outbox import enqueue

router = APIRouter()
EXT = {"queued":"queued","dispatched":"claimed","running":"running","waiting_user":"running",
       "waiting_external":"running","verifying":"running","succeeded":"succeeded",
       "partial":"partial","failed":"failed","cancelled":"cancelled","timed_out":"timed_out"}
def external_status(task): return EXT.get(task.status)  # draft etc -> None (internal only)

def not_found(): return HTTPException(404, detail={"code": "not_found"})

class CreateTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    objective: str
    task_type: str
    title: str | None = None
    required_agents: list = []
    payload: dict = {}
    idempotency_key: str | None = None
    deadline_seconds: int | None = None

class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str
    def checked(self):
        r = self.reason.strip()
        if not r or len(r) > 500:
            raise HTTPException(422, detail={"code": "reason_required"})
        return r

def _digest(body: CreateTask):
    raw = json.dumps(body.model_dump(exclude={"idempotency_key", "target_owner_principal_id"}), sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()

def create_task(db, ctx, body, effective_owner):
    if body.idempotency_key:
        existing = db.query(Task).filter_by(owner_principal_id=effective_owner,
                                            idempotency_key=body.idempotency_key).first()
        if existing:
            if existing.content_digest == _digest(body):
                enqueue(db, ctx, "task.create.replay", "task", existing.task_id)
                db.commit()
                return existing, True
            enqueue(db, ctx, "task.create", "task", existing.task_id, "denied", "idempotency_conflict")
            db.commit()
            raise HTTPException(409, detail={"code": "idempotency_conflict"})
    task = Task(objective=body.objective, title=body.title or "", status="queued",
                required_agents=body.required_agents, payload={**body.payload, "task_type": body.task_type},
                owner_principal_id=effective_owner, created_by_principal_id=ctx.principal_id, task_type=body.task_type,
                idempotency_key=body.idempotency_key, content_digest=_digest(body),
                deadline_at=(datetime.now(timezone.utc) + timedelta(seconds=body.deadline_seconds))
                if body.deadline_seconds else None)
    db.add(task)
    try:
        db.flush()
    except Exception:
        db.rollback()
        if body.idempotency_key:
            existing = db.query(Task).filter_by(owner_principal_id=effective_owner,
                                                idempotency_key=body.idempotency_key).first()
            if existing and existing.content_digest == _digest(body):
                return existing, True
            if existing:
                raise HTTPException(409, detail={"code": "idempotency_conflict"})
        raise
    db.add(TaskEvent(task_id=task.task_id, event_type="task.created", detail={"actor_type": ctx.principal_type}))
    enqueue(db, ctx, "task.create", "task", task.task_id)
    db.commit(); db.refresh(task)
    return task, False

def task_out(task, replay=False):
    return {"task_id": task.task_id, "status": external_status(task), "title": task.title,
            "deadline_at": task.deadline_at.isoformat() if task.deadline_at else None,
            "cancel_requested": bool(task.cancel_requested), "idempotent_replay": replay}

def own_task(db, ctx, task_id, action, for_update=False):
    try:
        from .lease import adjudicate
        adjudicate(db)
    except Exception:
        db.rollback()
    q = db.query(Task).filter_by(task_id=task_id, owner_principal_id=ctx.principal_id)
    if for_update and db.bind.dialect.name == "postgresql":
        q = q.with_for_update().execution_options(populate_existing=True)
    task = q.first()
    if task is None or external_status(task) is None:
        enqueue(db, ctx, action, "task", task_id, "denied", "not_owner_or_missing"); db.commit()
        raise not_found()
    return task

@router.post("/chatgpt/v1/tasks", status_code=201)
def cg_create(body: CreateTask, ctx=Depends(require_principal(["chatgpt"], ["tasks:create"])), db: Session = Depends(get_db)):
    task, replay = create_task(db, ctx, body, ctx.principal_id)
    return task_out(task, replay)

@router.get("/chatgpt/v1/tasks")
def cg_list(ctx=Depends(require_principal(["chatgpt"], ["tasks:read-own"])), db: Session = Depends(get_db)):
    rows = db.query(Task).filter_by(owner_principal_id=ctx.principal_id).all()
    enqueue(db, ctx, "task.list", "task", None); db.commit()
    return {"tasks": [task_out(t) for t in rows if external_status(t)]}

@router.get("/chatgpt/v1/tasks/{task_id}")
def cg_get(task_id: str, ctx=Depends(require_principal(["chatgpt"], ["tasks:read-own"])), db: Session = Depends(get_db)):
    task = own_task(db, ctx, task_id, "task.read")
    enqueue(db, ctx, "task.read", "task", task_id); db.commit()
    return task_out(task)

@router.get("/chatgpt/v1/tasks/{task_id}/events")
def cg_events(task_id: str, ctx=Depends(require_principal(["chatgpt"], ["tasks:read-own"])), db: Session = Depends(get_db)):
    own_task(db, ctx, task_id, "task.events.read")
    evs = db.query(TaskEvent).filter_by(task_id=task_id).order_by(TaskEvent.created_at).all()
    enqueue(db, ctx, "task.events.read", "task", task_id); db.commit()
    return {"events": [{"event_type": e.event_type, "actor_type": (e.detail or {}).get("actor_type")} for e in evs]}

@router.get("/chatgpt/v1/tasks/{task_id}/result")
def cg_result(task_id: str, ctx=Depends(require_principal(["chatgpt"], ["tasks:read-own"])), db: Session = Depends(get_db)):
    task = own_task(db, ctx, task_id, "task.result.read")
    enqueue(db, ctx, "task.result.read", "task", task_id); db.commit()
    return {"task_id": task_id, "status": external_status(task), "result": task.result}

def _artifacts(db, task_id):
    return db.query(Artifact).filter_by(task_id=task_id).all()
def _art_out(a):
    return {"artifact_id": a.artifact_id, "task_id": a.task_id, "filename": a.filename,
            "content_type": a.media_type, "sha256": a.sha256, "size_bytes": a.size_bytes,
            "created_at": a.created_at.isoformat() if a.created_at else None}

@router.get("/chatgpt/v1/tasks/{task_id}/artifacts")
def cg_artifacts(task_id: str, limit: int = 50, cursor: str | None = None,
                 ctx=Depends(require_principal(["chatgpt"], ["artifacts:read-own"])), db: Session = Depends(get_db)):
    if limit < 1 or limit > 100:
        raise HTTPException(422, detail={"code": "invalid_limit"})
    own_task(db, ctx, task_id, "artifact.list")
    q = db.query(Artifact).filter_by(task_id=task_id)
    if cursor:
        import base64 as _b64
        try:
            ts, aid = _b64.urlsafe_b64decode(cursor.encode()).decode().rsplit("|", 1)
            from datetime import datetime as _dt
            cts = _dt.fromisoformat(ts)
        except Exception:
            raise HTTPException(422, detail={"code": "invalid_cursor"})
        q = q.filter((Artifact.created_at > cts) |
                     ((Artifact.created_at == cts) & (Artifact.artifact_id > aid)))
    rows = q.order_by(Artifact.created_at, Artifact.artifact_id).limit(limit + 1).all()
    page, has_more = rows[:limit], len(rows) > limit
    next_cursor = None
    if has_more and page:
        import base64 as _b64
        last = page[-1]
        next_cursor = _b64.urlsafe_b64encode(
            f"{last.created_at.isoformat()}|{last.artifact_id}".encode()).decode()
    enqueue(db, ctx, "artifact.list", "task", task_id); db.commit()
    return {"items": [_art_out(a) for a in page], "next_cursor": next_cursor,
            "artifacts": [_art_out(a) for a in page]}

@router.get("/chatgpt/v1/tasks/{task_id}/artifacts/{artifact_id}")
def cg_artifact(task_id: str, artifact_id: str, ctx=Depends(require_principal(["chatgpt"], ["artifacts:read-own"])), db: Session = Depends(get_db)):
    own_task(db, ctx, task_id, "artifact.download")  # owner via Task join (authoritative)
    a = db.query(Artifact).filter_by(artifact_id=artifact_id, task_id=task_id).first()
    if a is None: raise not_found()
    enqueue(db, ctx, "artifact.download", "artifact", artifact_id); db.commit()
    return _art_out(a)

@router.post("/chatgpt/v1/tasks/{task_id}/cancel")
def cg_cancel(task_id: str, ctx=Depends(require_principal(["chatgpt"], ["tasks:cancel-own"])), db: Session = Depends(get_db)):
    task = own_task(db, ctx, task_id, "task.cancel", for_update=True)
    st = external_status(task)
    if st in ("succeeded", "partial", "failed", "cancelled", "timed_out"):
        enqueue(db, ctx, "task.cancel", "task", task_id, "denied", "terminal"); db.commit()
        raise HTTPException(409, detail={"code": "state_conflict"})
    if st == "running":
        from fastapi.responses import JSONResponse
        from datetime import timedelta as _td
        now = datetime.now(timezone.utc)
        task.cancel_requested = True; task.cancel_requested_at = now
        if task.lease_expires_at:
            exp = task.lease_expires_at
            if exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
            task.lease_expires_at = min(exp, now + _td(seconds=120))
        db.add(TaskEvent(task_id=task_id, event_type="task.cancel_requested", detail={"actor_type": "chatgpt"}))
        enqueue(db, ctx, "task.cancel_requested", "task", task_id); db.commit()
        return JSONResponse(status_code=202, content={"task_id": task_id, "status": "running", "cancel_requested": True})
    task.status = "cancelled"; task.lease_owner = None; task.lease_id = None
    task.lease_expires_at = None; task.execution_id = None
    task.fencing_token = (task.fencing_token or 0) + 1
    enqueue(db, ctx, "task.cancel", "task", task_id); db.commit()
    return {"task_id": task_id, "status": "cancelled"}

# Muse lease-bound artifact read (not artifacts:read-own)
def lease_task(db, ctx, task_id, lease_id, fencing_token):
    task = db.get(Task, task_id)
    now = datetime.now(timezone.utc)
    exp = task.lease_expires_at if task else None
    if exp is not None and exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
    ok = (task is not None and task.lease_owner == ctx.principal_id and task.lease_id == lease_id
          and task.fencing_token == fencing_token and exp is not None and exp > now
          and external_status(task) in ("claimed", "running"))
    if not ok:
        enqueue(db, ctx, "artifact.lease_read", "task", task_id, "denied", "lease_mismatch"); db.commit()
        raise not_found()
    return task

@router.get("/muse/v1/tasks/{task_id}/artifacts")
def muse_artifacts(task_id: str, lease_id: str, fencing_token: int,
                   ctx=Depends(require_principal(["muse"], ["tasks:execute"])), db: Session = Depends(get_db)):
    lease_task(db, ctx, task_id, lease_id, fencing_token)
    enqueue(db, ctx, "artifact.lease_list", "task", task_id); db.commit()
    return {"artifacts": [_art_out(a) for a in _artifacts(db, task_id)]}

# ADMIN
class PrincipalIn(BaseModel):
    type: str; display_name: str = ""
class AdminCreateTask(CreateTask):
    target_owner_principal_id: str

@router.post("/admin/v1/bootstrap", status_code=201)
def bootstrap(x_bootstrap_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    configured = os.environ.get("ADMIN_BOOTSTRAP_TOKEN", "")
    if not configured or configured.startswith("CHANGE_ME") or not x_bootstrap_token \
            or not secrets.compare_digest(x_bootstrap_token, configured):
        raise HTTPException(401, detail={"code": "unauthorized"})
    from .models import BootstrapState
    from sqlalchemy.exc import IntegrityError
    admin = Principal(type="admin", display_name="bootstrap-admin"); db.add(admin); db.flush()
    db.add(BootstrapState(id=1, admin_principal_id=admin.id))
    try:
        db.flush()  # PK conflict => concurrent/repeat bootstrap loses atomically
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, detail={"code": "bootstrap_disabled"})
    cred, token = issue_credential(db, admin)
    class C: principal_id = admin.id; principal_type = "admin"; correlation_id = "bootstrap"
    enqueue(db, C(), "admin.bootstrap", "principal", admin.id)
    db.commit()
    return {"principal_id": admin.id, "credential_id": cred.id, "token": token}

@router.post("/admin/v1/principals", status_code=201)
def admin_create_principal(body: PrincipalIn, ctx=Depends(require_principal(["admin"], ["admin:principals"])), db: Session = Depends(get_db)):
    if body.type not in ("chatgpt", "muse", "admin"):
        raise HTTPException(422, detail={"code": "invalid_principal_type"})
    p = Principal(type=body.type, display_name=body.display_name); db.add(p); db.flush()
    cred, token = issue_credential(db, p)
    enqueue(db, ctx, "principal.create", "principal", p.id); db.commit()
    return {"principal_id": p.id, "type": p.type, "credential_id": cred.id, "token": token}

@router.post("/admin/v1/principals/{principal_id}/revoke")
def admin_revoke_principal(principal_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["admin:principals"])), db: Session = Depends(get_db)):
    p = db.get(Principal, principal_id)
    if p is None: raise not_found()
    p.status = "revoked"
    for c in db.query(Credential).filter_by(principal_id=principal_id).all():
        if c.revoked_at is None: c.revoked_at = datetime.now(timezone.utc)
    enqueue(db, ctx, "principal.revoke", "principal", principal_id, reason=body.checked()); db.commit()
    return {"principal_id": principal_id, "status": "revoked"}

@router.post("/admin/v1/credentials/{credential_id}/rotate", status_code=201)
def admin_rotate(credential_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["admin:credentials"])), db: Session = Depends(get_db)):
    old = db.get(Credential, credential_id)
    if old is None: raise not_found()
    principal = db.get(Principal, old.principal_id)
    old.revoked_at = datetime.now(timezone.utc)
    cred, token = issue_credential(db, principal, scopes=list(old.scopes or []),
                                   rotation_version=(old.rotation_version or 1) + 1)
    enqueue(db, ctx, "credential.rotate", "credential", credential_id, reason=body.checked()); db.commit()
    return {"credential_id": cred.id, "token": token, "rotation_version": cred.rotation_version}

@router.delete("/admin/v1/credentials/{credential_id}")
def admin_revoke_cred(credential_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["admin:credentials"])), db: Session = Depends(get_db)):
    c = db.get(Credential, credential_id)
    if c is None: raise not_found()
    c.revoked_at = datetime.now(timezone.utc)
    enqueue(db, ctx, "credential.revoke", "credential", credential_id, reason=body.checked()); db.commit()
    return {"credential_id": credential_id, "revoked": True}

@router.post("/admin/v1/tasks", status_code=201)
def admin_create_task(body: AdminCreateTask, ctx=Depends(require_principal(["admin"], ["admin:tasks:create-for"])), db: Session = Depends(get_db)):
    owner = db.get(Principal, body.target_owner_principal_id)
    if owner is None or owner.type != "chatgpt":
        raise HTTPException(422, detail={"code": "invalid_target_owner"})
    task, replay = create_task(db, ctx, body, body.target_owner_principal_id)  # effective owner = target
    return task_out(task, replay)

@router.get("/admin/v1/tasks/{task_id}")
def admin_get_task(task_id: str, ctx=Depends(require_principal(["admin"], ["admin:tasks:read"])), db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if task is None: raise not_found()
    enqueue(db, ctx, "admin.task.read", "task", task_id); db.commit()
    return {**task_out(task), "owner_principal_id": task.owner_principal_id}

@router.get("/admin/v1/audit-logs")
def admin_audit(ctx=Depends(require_principal(["admin"], ["admin:audit:read"])), db: Session = Depends(get_db)):
    from .audit_outbox import deliver_pending
    deliver_pending(db)
    rows = db.query(AuditLog).order_by(AuditLog.created_at).all()
    return {"audit_logs": [{"actor": r.actor, "action": r.action, "detail": r.detail} for r in rows]}


# --- R4 ADMIN coverage: registry/providers/config/principal/credential/task/artifact/audit-outbox
from .models import Agent, Provider, SystemConfig, AuditOutbox
class TransferIn(BaseModel):
    target_principal_id: str; reason: str
class ProviderIn(BaseModel):
    name: str; reason: str = ""
class ConfigIn(BaseModel):
    value: dict; reason: str

@router.get("/admin/v1/agents")
def admin_agents(ctx=Depends(require_principal(["admin"], ["agents:read"])), db: Session = Depends(get_db)):
    enqueue(db, ctx, "admin.agents.list", "agent", None); db.commit()
    return {"agents": [{"agent_id": a.agent_id, "provider": a.provider, "status": a.status} for a in db.query(Agent).all()]}

@router.post("/admin/v1/providers", status_code=201)
def admin_provider_create(body: ProviderIn, ctx=Depends(require_principal(["admin"], ["providers:write"])), db: Session = Depends(get_db)):
    p = Provider(name=body.name); db.add(p); db.flush()
    enqueue(db, ctx, "admin.provider.create", "provider", p.id, reason=ReasonIn(reason=body.reason).checked()); db.commit()
    return {"id": p.id, "name": p.name, "status": p.status}
@router.get("/admin/v1/providers")
def admin_providers(ctx=Depends(require_principal(["admin"], ["providers:read"])), db: Session = Depends(get_db)):
    enqueue(db, ctx, "admin.providers.list", "provider", None); db.commit()
    return {"providers": [{"id": p.id, "name": p.name, "status": p.status} for p in db.query(Provider).all()]}
@router.delete("/admin/v1/providers/{provider_id}")
def admin_provider_delete(provider_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["providers:write"])), db: Session = Depends(get_db)):
    p = db.get(Provider, provider_id)
    if p is None: raise not_found()
    p.status = "disabled"; enqueue(db, ctx, "admin.provider.disable", "provider", provider_id, reason=body.checked()); db.commit()
    return {"id": provider_id, "status": "disabled"}

@router.get("/admin/v1/principals")
def admin_principals(ctx=Depends(require_principal(["admin"], ["principals:read"])), db: Session = Depends(get_db)):
    enqueue(db, ctx, "admin.principals.list", "principal", None); db.commit()
    return {"principals": [{"id": p.id, "type": p.type, "status": p.status} for p in db.query(Principal).all()]}
@router.patch("/admin/v1/principals/{principal_id}")
def admin_principal_disable(principal_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["admin:principals"])), db: Session = Depends(get_db)):
    p = db.get(Principal, principal_id)
    if p is None: raise not_found()
    p.status = "disabled"; enqueue(db, ctx, "principal.disable", "principal", principal_id, reason=body.checked()); db.commit()
    return {"principal_id": principal_id, "status": "disabled"}
@router.post("/admin/v1/principals/{principal_id}/credentials", status_code=201)
def admin_issue_cred(principal_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["admin:credentials"])), db: Session = Depends(get_db)):
    p = db.get(Principal, principal_id)
    if p is None: raise not_found()
    cred, token = issue_credential(db, p)
    enqueue(db, ctx, "credential.issue", "credential", cred.id, reason=body.checked()); db.commit()
    return {"credential_id": cred.id, "token": token}

@router.get("/admin/v1/config/{key}")
def admin_config_get(key: str, ctx=Depends(require_principal(["admin"], ["config:read"])), db: Session = Depends(get_db)):
    row = db.get(SystemConfig, key)
    enqueue(db, ctx, "admin.config.read", "config", key); db.commit()
    return {"key": key, "value": row.value if row else None}
@router.patch("/admin/v1/config/{key}")
def admin_config_set(key: str, body: ConfigIn, ctx=Depends(require_principal(["admin"], ["config:write"])), db: Session = Depends(get_db)):
    reason = ReasonIn(reason=body.reason).checked()
    row = db.get(SystemConfig, key) or SystemConfig(key=key)
    row.value = body.value; db.add(row)
    enqueue(db, ctx, "admin.config.update", "config", key, reason=reason); db.commit()
    return {"key": key, "value": body.value}

@router.get("/admin/v1/tasks")
def admin_tasks(ctx=Depends(require_principal(["admin"], ["admin:tasks:read"])), db: Session = Depends(get_db)):
    enqueue(db, ctx, "admin.tasks.list", "task", None); db.commit()
    return {"tasks": [{**task_out(t), "owner_principal_id": t.owner_principal_id} for t in db.query(Task).all()]}
@router.post("/admin/v1/tasks/{task_id}/cancel")
def admin_cancel(task_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["admin:tasks:cancel"])), db: Session = Depends(get_db)):
    reason = body.checked()
    task = db.get(Task, task_id)
    if task is None: raise not_found()
    if external_status(task) == "running":
        task.cancel_requested = True
        db.add(TaskEvent(task_id=task_id, event_type="task.cancel_requested", detail={"actor_type": "admin"}))
        enqueue(db, ctx, "admin.task.cancel_requested", "task", task_id, reason=reason); db.commit()
        return {"task_id": task_id, "status": "running", "cancel_requested": True}
    task.status = "cancelled"; task.lease_owner = None; task.fencing_token = (task.fencing_token or 0) + 1
    enqueue(db, ctx, "admin.task.cancel", "task", task_id, reason=reason); db.commit()
    return {"task_id": task_id, "status": "cancelled"}
@router.post("/admin/v1/tasks/{task_id}/transfer")
def admin_transfer(task_id: str, body: TransferIn, ctx=Depends(require_principal(["admin"], ["admin:tasks:transfer"])), db: Session = Depends(get_db)):
    reason = ReasonIn(reason=body.reason).checked()
    task = db.query(Task).filter_by(task_id=task_id).with_for_update().first(); target = db.get(Principal, body.target_principal_id)
    if task is None or target is None: raise not_found()
    if target.type != "chatgpt" or target.status != "active":
        enqueue(db, ctx, "admin.task.transfer", "task", task_id, "denied", "invalid_target", reason=reason); db.commit()
        raise HTTPException(422, detail={"code": "invalid_target_owner"})
    if task.idempotency_key:
        conflict = db.query(Task).filter_by(owner_principal_id=target.id,
                                            idempotency_key=task.idempotency_key).first()
        if conflict is not None and conflict.task_id != task.task_id:
            enqueue(db, ctx, "admin.task.transfer", "task", task_id, "denied", "idempotency_conflict", reason=reason); db.commit()
            raise HTTPException(409, detail={"code": "idempotency_conflict"})
    # atomic: owner + artifact owner sync + lease invalidation + fencing, one txn
    task.owner_principal_id = target.id
    db.query(Artifact).filter_by(task_id=task_id).update(
        {"owner_principal_id": target.id}, synchronize_session=False)
    task.lease_owner = None; task.lease_id = None; task.lease_expires_at = None
    task.execution_id = None; task.fencing_token = (task.fencing_token or 0) + 1
    if external_status(task) in ("claimed", "running"):
        task.status = "queued"; task.cancel_requested = False
    db.add(TaskEvent(task_id=task_id, event_type="task.transferred", detail={"actor_type": "admin"}))
    try:
        enqueue(db, ctx, "admin.task.transfer", "task", task_id, reason=reason)
        db.commit()
    except Exception as e:
        db.rollback()
        if "uq_task_owner_idempotency" in str(e):
            raise HTTPException(409, detail={"code": "idempotency_conflict"})
        raise HTTPException(503, detail={"code": "audit_unavailable"})
    return {"task_id": task_id, "owner_principal_id": target.id, "fencing_token": task.fencing_token}

@router.get("/admin/v1/tasks/{task_id}/artifacts")
def admin_artifacts(task_id: str, ctx=Depends(require_principal(["admin"], ["admin:tasks:read"])), db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None: raise not_found()
    enqueue(db, ctx, "admin.artifact.list", "task", task_id); db.commit()
    return {"artifacts": [_art_out(a) for a in _artifacts(db, task_id)]}
@router.delete("/admin/v1/tasks/{task_id}/artifacts/{artifact_id}")
def admin_artifact_delete(task_id: str, artifact_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["admin:artifacts:delete"])), db: Session = Depends(get_db)):
    a = db.query(Artifact).filter_by(artifact_id=artifact_id, task_id=task_id).first()
    if a is None: raise not_found()
    db.delete(a); enqueue(db, ctx, "admin.artifact.delete", "artifact", artifact_id, reason=body.checked()); db.commit()
    return {"artifact_id": artifact_id, "deleted": True}
@router.get("/admin/v1/audit-outbox/metrics")
def admin_outbox_metrics(ctx=Depends(require_principal(["admin"], ["admin:audit:read"])), db: Session = Depends(get_db)):
    from .audit_outbox import metrics
    return metrics(db)
@router.get("/admin/v1/audit-outbox/dead-letter")
def admin_dead_letter(ctx=Depends(require_principal(["admin"], ["admin:audit:read"])), db: Session = Depends(get_db)):
    rows = db.query(AuditOutbox).filter_by(status="failed").all()
    return {"dead_letter": [{"id": r.id, "attempts": r.attempts, "action": (r.payload or {}).get("action")} for r in rows]}
@router.post("/admin/v1/audit-outbox/{outbox_id}/replay")
def admin_outbox_replay(outbox_id: str, body: ReasonIn, ctx=Depends(require_principal(["admin"], ["audit:replay"])), db: Session = Depends(get_db)):
    row = db.get(AuditOutbox, outbox_id)
    if row is None: raise not_found()
    row.status = "pending"; row.attempts = 0; row.next_retry_at = None
    enqueue(db, ctx, "admin.audit_outbox.replay", "audit_outbox", outbox_id, reason=body.checked()); db.commit()
    return {"id": outbox_id, "status": "pending"}
