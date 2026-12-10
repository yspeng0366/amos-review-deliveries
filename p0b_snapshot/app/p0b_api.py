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

def _digest(body: CreateTask):
    raw = json.dumps(body.model_dump(exclude={"idempotency_key"}), sort_keys=True)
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
                owner_principal_id=effective_owner, created_by_principal_id=ctx.principal_id,
                idempotency_key=body.idempotency_key, content_digest=_digest(body),
                deadline_at=(datetime.now(timezone.utc) + timedelta(seconds=body.deadline_seconds))
                if body.deadline_seconds else None)
    db.add(task); db.flush()
    db.add(TaskEvent(task_id=task.task_id, event_type="task.created", detail={"actor_type": ctx.principal_type}))
    enqueue(db, ctx, "task.create", "task", task.task_id)
    db.commit(); db.refresh(task)
    return task, False

def task_out(task, replay=False):
    return {"task_id": task.task_id, "status": external_status(task), "title": task.title,
            "deadline_at": task.deadline_at.isoformat() if task.deadline_at else None,
            "cancel_requested": bool(task.cancel_requested), "idempotent_replay": replay}

def own_task(db, ctx, task_id, action):
    task = db.query(Task).filter_by(task_id=task_id, owner_principal_id=ctx.principal_id).first()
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
    return {"artifact_id": a.artifact_id, "filename": a.filename, "sha256": a.sha256, "size_bytes": a.size_bytes}

@router.get("/chatgpt/v1/tasks/{task_id}/artifacts")
def cg_artifacts(task_id: str, ctx=Depends(require_principal(["chatgpt"], ["artifacts:read-own"])), db: Session = Depends(get_db)):
    own_task(db, ctx, task_id, "artifact.list")
    enqueue(db, ctx, "artifact.list", "task", task_id); db.commit()
    return {"artifacts": [_art_out(a) for a in _artifacts(db, task_id)]}

@router.get("/chatgpt/v1/tasks/{task_id}/artifacts/{artifact_id}")
def cg_artifact(task_id: str, artifact_id: str, ctx=Depends(require_principal(["chatgpt"], ["artifacts:read-own"])), db: Session = Depends(get_db)):
    own_task(db, ctx, task_id, "artifact.download")  # owner via Task join (authoritative)
    a = db.query(Artifact).filter_by(artifact_id=artifact_id, task_id=task_id).first()
    if a is None: raise not_found()
    enqueue(db, ctx, "artifact.download", "artifact", artifact_id); db.commit()
    return _art_out(a)

@router.post("/chatgpt/v1/tasks/{task_id}/cancel")
def cg_cancel(task_id: str, ctx=Depends(require_principal(["chatgpt"], ["tasks:cancel-own"])), db: Session = Depends(get_db)):
    task = own_task(db, ctx, task_id, "task.cancel")
    st = external_status(task)
    if st in ("succeeded", "partial", "failed", "cancelled", "timed_out"):
        enqueue(db, ctx, "task.cancel", "task", task_id, "denied", "terminal"); db.commit()
        raise HTTPException(409, detail={"code": "state_conflict"})
    if st == "running":
        task.cancel_requested = True
        db.add(TaskEvent(task_id=task_id, event_type="task.cancel_requested", detail={"actor_type": "chatgpt"}))
        enqueue(db, ctx, "task.cancel_requested", "task", task_id); db.commit()
        return {"task_id": task_id, "status": "running", "cancel_requested": True, "http_status": 202}
    task.status = "cancelled"; task.lease_owner = None; task.fencing_token = (task.fencing_token or 0) + 1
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
    if db.query(Principal).filter_by(type="admin").first() is not None:
        raise HTTPException(409, detail={"code": "bootstrap_disabled"})  # one-time only
    admin = Principal(type="admin", display_name="bootstrap-admin"); db.add(admin); db.flush()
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
def admin_revoke_principal(principal_id: str, ctx=Depends(require_principal(["admin"], ["admin:principals"])), db: Session = Depends(get_db)):
    p = db.get(Principal, principal_id)
    if p is None: raise not_found()
    p.status = "revoked"
    for c in db.query(Credential).filter_by(principal_id=principal_id).all():
        if c.revoked_at is None: c.revoked_at = datetime.now(timezone.utc)
    enqueue(db, ctx, "principal.revoke", "principal", principal_id); db.commit()
    return {"principal_id": principal_id, "status": "revoked"}

@router.post("/admin/v1/credentials/{credential_id}/rotate", status_code=201)
def admin_rotate(credential_id: str, ctx=Depends(require_principal(["admin"], ["admin:credentials"])), db: Session = Depends(get_db)):
    old = db.get(Credential, credential_id)
    if old is None: raise not_found()
    principal = db.get(Principal, old.principal_id)
    old.revoked_at = datetime.now(timezone.utc)
    cred, token = issue_credential(db, principal, scopes=list(old.scopes or []),
                                   rotation_version=(old.rotation_version or 1) + 1)
    enqueue(db, ctx, "credential.rotate", "credential", credential_id); db.commit()
    return {"credential_id": cred.id, "token": token, "rotation_version": cred.rotation_version}

@router.delete("/admin/v1/credentials/{credential_id}")
def admin_revoke_cred(credential_id: str, ctx=Depends(require_principal(["admin"], ["admin:credentials"])), db: Session = Depends(get_db)):
    c = db.get(Credential, credential_id)
    if c is None: raise not_found()
    c.revoked_at = datetime.now(timezone.utc)
    enqueue(db, ctx, "credential.revoke", "credential", credential_id); db.commit()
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
