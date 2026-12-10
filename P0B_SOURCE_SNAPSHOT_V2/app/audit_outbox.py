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

def enqueue(db: Session, ctx, action, resource_type, resource_id, outcome="success",
            failure_reason=None, execution_id=None, dedupe_key=None, reason=None):
    payload = {"principal_id": getattr(ctx, "principal_id", None),
               "principal_type": getattr(ctx, "principal_type", None),
               "action": action, "resource_type": resource_type, "resource_id": resource_id,
               "correlation_id": getattr(ctx, "correlation_id", None),
               "execution_id": execution_id, "outcome": outcome, "failure_reason": failure_reason, "reason": reason}
    row = AuditOutbox(dedupe_key=dedupe_key or uuid.uuid4().hex, payload=payload)
    db.add(row); db.flush()
    return row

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
        try:
            with db.begin_nested():
                p = row.payload or {}
                db.add(AuditLog(actor=p.get("principal_id") or "system", action=p.get("action", ""),
                                detail=p, dedupe_key=row.dedupe_key))
                db.flush()
        except IntegrityError:
            # idempotent success ONLY if dedupe_key row truly exists
            db.rollback()
            exists = db.query(AuditLog).filter_by(dedupe_key=row.dedupe_key).first()
            if exists is None:
                row = db.get(AuditOutbox, row.id)
                row.attempts = (row.attempts or 0) + 1
                _health["last_error_at"] = now.isoformat(); _health["last_error_class"] = "integrity_error"
                if row.attempts >= MAX_ATTEMPTS:
                    row.status = "failed"; failed += 1
                else:
                    row.next_retry_at = now + timedelta(seconds=min(300, 2 ** row.attempts))
                continue
        except Exception:
            row.attempts = (row.attempts or 0) + 1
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
    return {"pending": pending, "dead_letter": dead, "oldest_pending_age_seconds": age,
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
            except Exception:
                pass
            time.sleep(interval)
    threading.Thread(target=loop, daemon=True, name="audit-outbox-deliverer").start()
def stop_background_deliverer(): _stop.set()
