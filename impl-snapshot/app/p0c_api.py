"""P0-C1 Muse execution protocol endpoints."""
import asyncio, json, re, time
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from .db import get_db
from .models import Task, TaskEvent
from .principal_auth import require_principal
from .audit_outbox import enqueue
from .lease import (adjudicate, do_claim, validate_lease, receipt_replay, write_receipt, lock_task,
                    deny, now_utc, aware, EXT, MAX_CLAIMS, LEASE_SECONDS)
from .rate_limit import check_claim_rate, acquire_slots, release_slots

router = APIRouter()
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9._-]{16,}|password\s*[:=]\s*\S+)", re.I)

class ClaimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supported_task_types: list[str] = Field(min_length=1, max_length=32)
    claim_request_id: str = Field(min_length=1, max_length=100)
    capabilities: list[str] = []
    max_tasks: int = Field(default=1, ge=1, le=10)
    wait_seconds: int = Field(default=0, ge=0, le=25)

class LeaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lease_id: str
    fencing_token: int

class ProgressIn(LeaseIn):
    message: str = Field(default="", max_length=2000)

class ResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str
    lease_id: str
    fencing_token: int
    execution_id: str
    status: str
    summary: str = Field(default="", max_length=1000)
    output: dict | list | str | None = None
    error: dict | None = None
    artifacts: list[str] = Field(default=[], max_length=100)

@router.post("/muse/v1/tasks/claim")
async def claim(request: Request, body: ClaimIn, ctx=Depends(require_principal(["muse"], ["tasks:claim"])),
          db: Session = Depends(get_db)):
    if any(not t.strip() for t in body.supported_task_types):
        raise HTTPException(422, detail={"code": "invalid_task_type"})
    await run_in_threadpool(check_claim_rate, db, ctx.principal_id)
    holder = None
    try:
        if body.wait_seconds > 0:
            holder = await run_in_threadpool(acquire_slots, db, ctx.principal_id, body.wait_seconds)
            deadline = time.time() + body.wait_seconds
            def _available():
                a = db.query(Task).filter(
                    Task.status == "queued", Task.task_type.in_(body.supported_task_types),
                    Task.claim_count < MAX_CLAIMS).first()
                db.rollback()
                return a
            while True:
                if await request.is_disconnected():
                    return {"tasks": []}  # finally releases slots promptly
                available = await run_in_threadpool(_available)
                if available or time.time() >= deadline:
                    break
                await asyncio.sleep(0.5)
        return await run_in_threadpool(do_claim, db, ctx, body.supported_task_types,
                        body.capabilities, body.max_tasks, body.claim_request_id)
    finally:
        if holder:
            try: await run_in_threadpool(release_slots, db, holder)
            except Exception: db.rollback()

def _commit_or_503(db):
    try: db.commit()
    except Exception:
        db.rollback(); raise HTTPException(503, detail={"code": "audit_unavailable"})

@router.post("/muse/v1/tasks/{task_id}/ack")
def ack(task_id: str, body: LeaseIn, ctx=Depends(require_principal(["muse"], ["tasks:claim"])),
        db: Session = Depends(get_db)):
    t = validate_lease(db, ctx, task_id, body.lease_id, body.fencing_token, "task.ack")
    if t.cancel_requested:
        deny(db, ctx, "task.ack", task_id, 409, "cancel_requested")
    if EXT.get(t.status) == "claimed":
        t.status = "running"
        db.add(TaskEvent(task_id=task_id, event_type="task.ack", detail={"actor_type": "muse"}))
    enqueue(db, ctx, "task.ack", "task", task_id, execution_id=t.execution_id)
    _commit_or_503(db)
    return {"task_id": task_id, "status": "running"}

@router.post("/muse/v1/tasks/{task_id}/renew")
def renew(task_id: str, body: LeaseIn, ctx=Depends(require_principal(["muse"], ["tasks:execute"])),
          db: Session = Depends(get_db)):
    t = validate_lease(db, ctx, task_id, body.lease_id, body.fencing_token, "task.renew")
    if t.cancel_requested:
        deny(db, ctx, "task.renew", task_id, 409, "cancel_requested")
    new_exp = now_utc() + timedelta(seconds=LEASE_SECONDS)
    if t.deadline_at: new_exp = min(new_exp, aware(t.deadline_at))
    if new_exp > aware(t.lease_expires_at):
        t.lease_expires_at = new_exp
    enqueue(db, ctx, "task.renew", "task", task_id, execution_id=t.execution_id)
    _commit_or_503(db)
    return {"task_id": task_id, "lease_expires_at": aware(t.lease_expires_at).isoformat()}

@router.post("/muse/v1/tasks/{task_id}/progress", status_code=202)
def progress(task_id: str, body: ProgressIn, ctx=Depends(require_principal(["muse"], ["tasks:execute"])),
             db: Session = Depends(get_db)):
    t = validate_lease(db, ctx, task_id, body.lease_id, body.fencing_token, "task.progress",
                       allow_statuses=("running",))
    if t.cancel_requested:
        deny(db, ctx, "task.progress", task_id, 409, "cancel_requested")
    if SECRET_RE.search(body.message or ""):
        deny(db, ctx, "task.progress", task_id, 422, "secret_in_payload")
    now = now_utc()
    updated = db.query(Task).filter(
        Task.task_id == task_id, Task.lease_owner == ctx.principal_id,
        Task.lease_id == body.lease_id, Task.fencing_token == body.fencing_token,
        Task.status == "running", Task.cancel_requested.is_(False),
        (Task.last_progress_at.is_(None)) | (Task.last_progress_at <= now - timedelta(seconds=5))
    ).update({"last_progress_at": now}, synchronize_session=False)
    if not updated:
        db.rollback()
        raise HTTPException(429, detail={"code": "progress_rate_limited"}, headers={"Retry-After": "5"})
    db.add(TaskEvent(task_id=task_id, event_type="task.progress",
                     detail={"actor_type": "muse", "message": body.message}))
    enqueue(db, ctx, "task.progress", "task", task_id, execution_id=t.execution_id)
    _commit_or_503(db)
    return {"task_id": task_id, "status": "running"}

@router.post("/muse/v1/tasks/{task_id}/result")
def result(task_id: str, body: ResultIn, ctx=Depends(require_principal(["muse"], ["tasks:execute"])),
           db: Session = Depends(get_db)):
    if body.schema_version != "1.0" or body.status not in ("succeeded", "partial", "failed"):
        raise HTTPException(422, detail={"code": "invalid_result_envelope"})
    if body.output is not None and len(json.dumps(body.output).encode()) > 256 * 1024:
        raise HTTPException(422, detail={"code": "output_too_large"})
    if SECRET_RE.search(body.summary or "") or (body.output and SECRET_RE.search(json.dumps(body.output))):
        deny(db, ctx, "task.result", task_id, 422, "secret_in_payload")
    t = lock_task(db, task_id)
    # idempotent replay by execution_id
    if t is not None and EXT.get(t.status) in ("succeeded", "partial", "failed") \
            and (t.result or {}).get("execution_id") == body.execution_id \
            and (t.result or {}).get("lease_owner") == ctx.principal_id:
        return {"task_id": task_id, "status": EXT.get(t.status), "idempotent_replay": True}
    t = validate_lease(db, ctx, task_id, body.lease_id, body.fencing_token, "task.result",
                       execution_id=body.execution_id)
    if t.cancel_requested:
        # cancel-request committed first wins; result must go through cancel-ack
        deny(db, ctx, "task.result", task_id, 409, "cancel_requested")
    # P0-C2 §6.1: artifact references must bind this task + owner (in-lock)
    if body.artifacts:
        from .models import Artifact as _Art
        rows = db.query(_Art).filter(_Art.artifact_id.in_(body.artifacts)).all()
        by_id = {a.artifact_id: a for a in rows}
        for aid in body.artifacts:
            a = by_id.get(aid)
            if a is None or a.task_id != task_id or a.owner_principal_id != t.owner_principal_id:
                deny(db, ctx, "task.result", task_id, 422, "artifact_reference_invalid")
    t.status = body.status
    t.result = {"schema_version": "1.0", "status": body.status, "summary": body.summary,
                "output": body.output, "error": body.error, "artifacts": body.artifacts,
                "execution_id": body.execution_id, "lease_owner": ctx.principal_id}
    if body.error: t.error = body.error
    t.completed_at = now_utc(); t.cancel_requested = False; t.cancel_requested_at = None
    exec_id = t.execution_id
    t.lease_owner = None; t.lease_id = None; t.lease_expires_at = None; t.execution_id = None
    t.fencing_token = (t.fencing_token or 0) + 1
    db.add(TaskEvent(task_id=task_id, event_type="task.result", detail={"actor_type": "muse", "status": body.status}))
    enqueue(db, ctx, "task.result", "task", task_id, execution_id=exec_id)
    _commit_or_503(db)
    return {"task_id": task_id, "status": body.status, "idempotent_replay": False}

@router.post("/muse/v1/tasks/{task_id}/release")
def release(task_id: str, body: LeaseIn, ctx=Depends(require_principal(["muse"], ["tasks:execute"])),
            db: Session = Depends(get_db)):
    replay = receipt_replay(db, ctx, task_id, body.lease_id, body.fencing_token, "release")
    if replay: return replay
    t = validate_lease(db, ctx, task_id, body.lease_id, body.fencing_token, "task.release")
    if t.cancel_requested:
        deny(db, ctx, "task.release", task_id, 409, "cancel_requested")
    if (t.claim_count or 0) >= MAX_CLAIMS:
        resp = {"task_id": task_id, "status": "failed", "idempotent_replay": False}
        write_receipt(db, t, ctx, "release", "failed", resp)
        t.status = "failed"; t.error = {"code": "max_claims_exceeded"}; t.completed_at = now_utc()
        t.lease_owner = None; t.lease_id = None; t.lease_expires_at = None; t.execution_id = None
        t.fencing_token = (t.fencing_token or 0) + 1
        db.add(TaskEvent(task_id=task_id, event_type="task.failed", detail={"actor_type": "muse"}))
        enqueue(db, ctx, "task.release", "task", task_id)
        _commit_or_503(db); return resp
    resp = {"task_id": task_id, "status": "queued", "idempotent_replay": False}
    write_receipt(db, t, ctx, "release", "queued", resp)
    t.status = "queued"
    t.lease_owner = None; t.lease_id = None; t.lease_expires_at = None; t.execution_id = None
    db.add(TaskEvent(task_id=task_id, event_type="task.released", detail={"actor_type": "muse"}))
    enqueue(db, ctx, "task.release", "task", task_id)
    _commit_or_503(db)
    return resp

@router.post("/muse/v1/tasks/{task_id}/cancel-ack")
def cancel_ack(task_id: str, body: LeaseIn, ctx=Depends(require_principal(["muse"], ["tasks:execute"])),
               db: Session = Depends(get_db)):
    replay = receipt_replay(db, ctx, task_id, body.lease_id, body.fencing_token, "cancel_ack")
    if replay: return replay
    t = validate_lease(db, ctx, task_id, body.lease_id, body.fencing_token, "task.cancel_ack",
                       allow_statuses=("running",))
    if not t.cancel_requested:
        deny(db, ctx, "task.cancel_ack", task_id, 409, "cancel_not_requested")
    resp = {"task_id": task_id, "status": "cancelled", "idempotent_replay": False}
    write_receipt(db, t, ctx, "cancel_ack", "cancelled", resp)
    t.status = "cancelled"; t.completed_at = now_utc()
    t.lease_owner = None; t.lease_id = None; t.lease_expires_at = None; t.execution_id = None
    t.fencing_token = (t.fencing_token or 0) + 1
    db.add(TaskEvent(task_id=task_id, event_type="task.cancelled", detail={"actor_type": "muse"}))
    enqueue(db, ctx, "task.cancel_ack", "task", task_id)
    _commit_or_503(db)
    return resp
