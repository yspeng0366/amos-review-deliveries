"""Transactional audit outbox with reliable delivery (R13/R5).
Enqueue in caller's transaction; background deliverer claims rows with
FOR UPDATE SKIP LOCKED on PostgreSQL, dedupe_key unique in audit_logs,
exponential backoff, dead-letter after 20 attempts."""
import threading, time, uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from .models import AuditLog, AuditOutbox

MAX_ATTEMPTS = 20
_stop = threading.Event()
_health = {"delivered_total": 0, "last_success_at": None, "last_error_at": None, "last_error_class": None}

class AuditUnavailable(Exception):
    """Audit persistence failed; caller transaction is rolled back (fail closed)."""

def enqueue(db: Session, ctx, action, resource_type, resource_id, outcome="success",
            failure_reason=None, execution_id=None, dedupe_key=None, reason=None):
    payload = {"principal_id": getattr(ctx, "principal_id", None),
               "principal_type": getattr(ctx, "principal_type", None),
               "action": action, "resource_type": resource_type, "resource_id": resource_id,
               "correlation_id": getattr(ctx, "correlation_id", None),
               "execution_id": execution_id, "outcome": outcome, "failure_reason": failure_reason, "reason": reason}
    row = AuditOutbox(dedupe_key=dedupe_key or uuid.uuid4().hex, payload=payload)
    db.add(row)
    try:
        db.flush()
    except Exception as e:
        # Fail closed: undo the caller's uncommitted side effect too, so a
        # sensitive operation never succeeds without its audit record.
        db.rollback()
        raise AuditUnavailable("audit_unavailable") from e
    return row

def audit_event_fingerprint(payload: dict) -> str:
    import hashlib, json
    semantic = {k: payload.get(k) for k in
        ["principal_id", "principal_type", "action", "resource_type", "resource_id", "outcome",
         "failure_reason", "reason", "correlation_id", "execution_id"]}
    semantic["payload"] = {k: v for k, v in payload.items() if k not in semantic
                           and k not in ("attempts", "next_retry_at", "delivered_at", "worker_id")}
    canonical = json.dumps(semantic, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()

class AuditDedupeConflict(Exception):
    pass

def deliver_pending(db: Session, limit=100) -> dict:
    now = datetime.now(timezone.utc)
    q = (db.query(AuditOutbox).filter(AuditOutbox.status == "pending")
         .filter((AuditOutbox.next_retry_at.is_(None)) | (AuditOutbox.next_retry_at <= now))
         .order_by(AuditOutbox.created_at).limit(limit))
    if db.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    rows = q.all()
    delivered = failed = 0
    for row in rows:
        p = row.payload or {}
        fp = audit_event_fingerprint(p)
        try:
            with db.begin_nested():  # savepoint only; never outer rollback
                db.add(AuditLog(actor=p.get("principal_id") or "system", action=p.get("action", ""),
                                detail=p, dedupe_key=row.dedupe_key, event_fingerprint=fp))
                db.flush()
        except IntegrityError:
            existing = db.query(AuditLog).filter_by(dedupe_key=row.dedupe_key).one_or_none()
            if existing is None or existing.event_fingerprint != fp:
                # non-dedupe integrity error or dedupe conflict: failure path
                row.attempts = (row.attempts or 0) + 1
                _health["last_error_at"] = now.isoformat()
                _health["last_error_class"] = "dedupe_conflict" if existing else "integrity_error"
                if row.attempts >= MAX_ATTEMPTS:
                    row.status = "failed"; failed += 1
                else:
                    row.next_retry_at = now + timedelta(seconds=min(300, 2 ** row.attempts))
                continue
            # same key + same fingerprint: idempotent success
        except Exception as e:
            row.attempts = (row.attempts or 0) + 1
            _health["last_error_at"] = now.isoformat(); _health["last_error_class"] = type(e).__name__
            if row.attempts >= MAX_ATTEMPTS:
                row.status = "failed"; failed += 1
            else:
                row.next_retry_at = now + timedelta(seconds=min(300, 2 ** row.attempts))
            continue
        row.status = "delivered"; row.delivered_at = now; delivered += 1
        _health["delivered_total"] += 1; _health["last_success_at"] = now.isoformat()
    db.commit()
    return {"delivered": delivered, "failed": failed}

def metrics(db: Session) -> dict:
    now = datetime.now(timezone.utc)
    pending = db.query(func.count(AuditOutbox.id)).filter_by(status="pending").scalar()
    dead = db.query(func.count(AuditOutbox.id)).filter_by(status="failed").scalar()
    oldest = db.query(func.min(AuditOutbox.created_at)).filter_by(status="pending").scalar()
    age = None
    if oldest:
        if oldest.tzinfo is None: oldest = oldest.replace(tzinfo=timezone.utc)
        age = (now - oldest).total_seconds()
    return {"running": bool(getattr(start_background_deliverer, "_started", False)) and not _stop.is_set(), "pending_count": pending, "dead_letter_count": dead, "oldest_pending_seconds": age, "failed_total": dead,
            "delivered_total": _health["delivered_total"], "last_success_at": _health["last_success_at"],
            "last_error_at": _health["last_error_at"], "last_error_class": _health["last_error_class"],
            "deliverer_alive": bool(getattr(start_background_deliverer, "_started", False)) and not _stop.is_set()}

def start_background_deliverer(interval=5.0):
    if getattr(start_background_deliverer, "_started", False): return
    start_background_deliverer._started = True
    def loop():
        from .db import SessionLocal
        while not _stop.is_set():
            try:
                db = SessionLocal()
                try: deliver_pending(db)
                finally: db.close()
            except Exception as e:
                _health["last_error_at"] = datetime.now(timezone.utc).isoformat()
                _health["last_error_class"] = type(e).__name__
            time.sleep(interval)
    threading.Thread(target=loop, daemon=True, name="audit-outbox-deliverer").start()
def stop_background_deliverer(): _stop.set()
