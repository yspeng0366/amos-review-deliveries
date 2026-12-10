"""P0-C1 lease protocol core: adjudication, claim, seven-tuple validation."""
import hashlib, json, uuid
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import or_, text
from .models import Task, TaskEvent, ClaimRequest, LeaseReceipt
from .audit_outbox import enqueue

LEASE_SECONDS = 120
MAX_CLAIMS = 5
TERMINAL = ("succeeded", "partial", "failed", "cancelled", "timed_out")
EXT = {"queued": "queued", "dispatched": "claimed", "running": "running",
       "waiting_user": "running", "waiting_external": "running", "verifying": "running",
       "succeeded": "succeeded", "partial": "partial", "failed": "failed",
       "cancelled": "cancelled", "timed_out": "timed_out"}

def now_utc():
    return datetime.now(timezone.utc)

def aware(dt):
    if dt is None: return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

class SysCtx:
    principal_id = None; principal_type = "system"; correlation_id = "adjudicate"

def _clear_lease(t):
    t.lease_owner = None; t.lease_id = None; t.lease_expires_at = None; t.execution_id = None

def _transition(db, t, status, event, ctx, error=None):
    t.status = status
    if error: t.error = error
    if status in TERMINAL: t.completed_at = now_utc()
    db.add(TaskEvent(task_id=t.task_id, event_type=event, detail={"actor_type": getattr(ctx, "principal_type", "system")}))
    enqueue(db, ctx, event, "task", t.task_id, execution_id=t.execution_id)

def adjudicate(db, now=None, batch_limit=200, ctx=None):
    """Unified lazy/scanner adjudication. Caller commits. Returns count changed."""
    now = now or now_utc(); ctx = ctx or SysCtx()
    q = db.query(Task).filter(
        Task.status.in_(["queued", "dispatched", "running", "waiting_user", "waiting_external", "verifying"]),
        or_((Task.deadline_at.isnot(None)) & (Task.deadline_at <= now),
            (Task.lease_expires_at.isnot(None)) & (Task.lease_expires_at <= now),
            (Task.status == "queued") & (Task.claim_count >= MAX_CLAIMS)))
    if db.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    rows = q.limit(batch_limit).all()
    changed = 0
    for t in rows:
        deadline = aware(t.deadline_at); lease_exp = aware(t.lease_expires_at)
        if deadline and deadline <= now and t.status not in TERMINAL:
            _clear_lease(t); t.fencing_token = (t.fencing_token or 0) + 1
            _transition(db, t, "timed_out", "task.timed_out", ctx); changed += 1
        elif t.cancel_requested and lease_exp and lease_exp <= now:
            _clear_lease(t); t.fencing_token = (t.fencing_token or 0) + 1
            _transition(db, t, "cancelled", "task.cancelled", ctx); changed += 1
        elif lease_exp and lease_exp <= now and t.status != "queued":
            if (t.claim_count or 0) >= MAX_CLAIMS:
                _clear_lease(t); t.fencing_token = (t.fencing_token or 0) + 1
                _transition(db, t, "failed", "task.failed", ctx, {"code": "max_claims_exceeded"}); changed += 1
            else:
                _clear_lease(t); t.cancel_requested = False; t.cancel_requested_at = None
                t.fencing_token = (t.fencing_token or 0) + 1
                _transition(db, t, "queued", "task.reclaimed", ctx); changed += 1
        elif t.status == "queued" and (t.claim_count or 0) >= MAX_CLAIMS:
            _transition(db, t, "failed", "task.failed", ctx, {"code": "max_claims_exceeded"})
            t.fencing_token = (t.fencing_token or 0) + 1; changed += 1
    db.flush()
    return changed

def claim_digest(types, capabilities, max_tasks):
    raw = json.dumps({"t": sorted(set(types)), "c": sorted(set(capabilities or [])), "m": max_tasks}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()

def _compatible(t, capabilities):
    req = t.required_agents or []
    return (not req) or bool(set(req) & set(capabilities or []))

def do_claim(db, ctx, types, capabilities, max_tasks, claim_request_id):
    """Single transaction claim with insert-first idempotency. Commits."""
    now = now_utc(); digest = claim_digest(types, capabilities, max_tasks)
    dialect = db.bind.dialect.name
    if dialect == "postgresql":
        db.execute(text("SET LOCAL lock_timeout = '5s'"))
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        stmt = pg_insert(ClaimRequest).values(
            id=uuid.uuid4().hex, principal_id=ctx.principal_id,
            claim_request_id=claim_request_id, request_digest=digest, response_json=None
        ).on_conflict_do_nothing(index_elements=["principal_id", "claim_request_id"]).returning(ClaimRequest.id)
        won = db.execute(stmt).scalar()
    else:
        from sqlalchemy.dialects.sqlite import insert as lite_insert
        stmt = lite_insert(ClaimRequest).values(
            id=uuid.uuid4().hex, principal_id=ctx.principal_id,
            claim_request_id=claim_request_id, request_digest=digest, response_json=None
        ).on_conflict_do_nothing(index_elements=["principal_id", "claim_request_id"])
        won = db.execute(stmt).rowcount
    if not won:
        db.rollback()
        existing = db.query(ClaimRequest).filter_by(
            principal_id=ctx.principal_id, claim_request_id=claim_request_id).first()
        if existing is None:
            raise HTTPException(503, detail={"code": "claim_conflict_retry"})
        if existing.request_digest != digest:
            enqueue(db, ctx, "task.claim", "task", None, "denied", "idempotency_conflict"); db.commit()
            raise HTTPException(409, detail={"code": "idempotency_conflict"})
        return existing.response_json or {"tasks": []}
    adjudicate(db, now, ctx=ctx)
    batch = min(200, max(50, max_tasks * 10))
    scanned, scanned_ids, chosen = 0, [], []
    while len(chosen) < max_tasks and scanned < 1000:
        q = db.query(Task.task_id).filter(
            Task.status == "queued", Task.task_type.in_(types), Task.task_type.isnot(None),
            Task.claim_count < MAX_CLAIMS,
            or_(Task.deadline_at.is_(None), Task.deadline_at > now))
        if scanned_ids:
            q = q.filter(~Task.task_id.in_(scanned_ids))
        ids = [r[0] for r in q.order_by(Task.created_at, Task.task_id).limit(batch).all()]
        if not ids: break
        for tid in ids:
            if len(chosen) >= max_tasks or scanned >= 1000: break
            scanned += 1; scanned_ids.append(tid)
            tq = db.query(Task).filter_by(task_id=tid, status="queued")
            if dialect == "postgresql":
                tq = tq.with_for_update(skip_locked=True)
            t = tq.first()
            if t is None: continue  # locked by concurrent claim
            if _compatible(t, capabilities): chosen.append(t)
        if len(ids) < batch: break
    exhausted = scanned >= 1000 and len(chosen) < max_tasks
    out = []
    for t in chosen:
        t.status = "dispatched"; t.lease_owner = ctx.principal_id
        t.lease_id = uuid.uuid4().hex; t.execution_id = uuid.uuid4().hex
        t.fencing_token = (t.fencing_token or 0) + 1
        t.claim_count = (t.claim_count or 0) + 1
        exp = now + timedelta(seconds=LEASE_SECONDS)
        if t.deadline_at: exp = min(exp, aware(t.deadline_at))
        t.lease_expires_at = exp
        db.add(TaskEvent(task_id=t.task_id, event_type="task.claimed", detail={"actor_type": "muse"}))
        out.append({"task_id": t.task_id, "objective": t.objective, "payload": t.payload,
                    "required_agents": t.required_agents,
                    "deadline_at": aware(t.deadline_at).isoformat() if t.deadline_at else None,
                    "lease_id": t.lease_id, "fencing_token": t.fencing_token,
                    "lease_expires_at": exp.isoformat(), "execution_id": t.execution_id})
    resp = {"tasks": out}
    rec = db.query(ClaimRequest).filter_by(principal_id=ctx.principal_id,
                                           claim_request_id=claim_request_id).first()
    rec.response_json = resp
    outcome = "empty" if not out else "success"
    if exhausted: outcome = "candidate_window_exhausted"
    enqueue(db, ctx, "task.claim", "task", out[0]["task_id"] if out else None,
            outcome if outcome != "success" else "success",
            None if outcome == "success" else outcome)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(503, detail={"code": "audit_unavailable"})
    return resp

def deny(db, ctx, action, task_id, status, code):
    db.rollback()
    enqueue(db, ctx, action, "task", task_id, "denied", code); db.commit()
    raise HTTPException(status, detail={"code": code})

def lock_task(db, task_id):
    """Row-lock task (PG FOR UPDATE, populate_existing) so lease-bound
    mutations serialize: first committer wins, loser re-validates in-lock."""
    q = db.query(Task).filter_by(task_id=task_id)
    if db.bind.dialect.name == "postgresql":
        q = q.with_for_update().execution_options(populate_existing=True)
    return q.first()

def validate_lease(db, ctx, task_id, lease_id, fencing_token, action,
                   execution_id=None, allow_statuses=("claimed", "running")):
    t = lock_task(db, task_id)
    if t is None:
        deny(db, ctx, action, task_id, 404, "not_found")
    if EXT.get(t.status) in TERMINAL:
        if t.lease_owner == ctx.principal_id or (t.result or {}).get("lease_owner") == ctx.principal_id:
            deny(db, ctx, action, task_id, 409, "state_conflict")
        deny(db, ctx, action, task_id, 404, "not_found")
    if t.lease_owner != ctx.principal_id:
        deny(db, ctx, action, task_id, 404, "not_found")
    if t.lease_id != lease_id or t.fencing_token != fencing_token:
        deny(db, ctx, action, task_id, 409, "stale_fencing_token")
    if execution_id is not None and t.execution_id != execution_id:
        deny(db, ctx, action, task_id, 409, "execution_mismatch")
    exp = aware(t.lease_expires_at)
    if exp is None or exp <= now_utc():
        deny(db, ctx, action, task_id, 410, "lease_expired")
    if EXT.get(t.status) not in allow_statuses:
        deny(db, ctx, action, task_id, 409, "state_conflict")
    return t

def receipt_replay(db, ctx, task_id, lease_id, fencing_token, action):
    """Return replay response dict or None; raise on principal/fencing mismatch per §5.5."""
    r = db.query(LeaseReceipt).filter_by(task_id=task_id, lease_id=lease_id, action=action).first()
    if r is None: return None
    if r.principal_id != ctx.principal_id:
        deny(db, ctx, f"task.{action}", task_id, 404, "not_found")
    if r.fencing_token != fencing_token:
        deny(db, ctx, f"task.{action}", task_id, 409, "stale_fencing_token")
    t = lock_task(db, task_id)
    if t is None:
        deny(db, ctx, f"task.{action}", task_id, 404, "not_found")
    enqueue(db, ctx, f"task.{action}", "task", task_id, "success", "idempotent_replay"); db.commit()
    return {"task_id": task_id, "status": EXT.get(t.status), "idempotent_replay": True,
            "lease_receipt_id": r.id, "original_result_status": r.result_status}

def write_receipt(db, t, ctx, action, result_status, response):
    db.add(LeaseReceipt(task_id=t.task_id, lease_id=t.lease_id, principal_id=ctx.principal_id,
                        action=action, fencing_token=t.fencing_token, execution_id=t.execution_id,
                        result_status=result_status, response_json=response))
