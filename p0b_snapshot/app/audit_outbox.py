"""Transactional audit outbox: enqueue in caller's transaction, deliver async."""
import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from .models import AuditLog, AuditOutbox

def enqueue(db: Session, ctx, action, resource_type, resource_id, outcome="success",
            failure_reason=None, execution_id=None, dedupe_key=None):
    payload = {"principal_id": getattr(ctx, "principal_id", None),
               "principal_type": getattr(ctx, "principal_type", None),
               "action": action, "resource_type": resource_type,
               "resource_id": resource_id,
               "correlation_id": getattr(ctx, "correlation_id", None),
               "execution_id": execution_id, "outcome": outcome,
               "failure_reason": failure_reason}
    row = AuditOutbox(dedupe_key=dedupe_key or uuid.uuid4().hex, payload=payload)
    db.add(row); db.flush()
    return row

def deliver_pending(db: Session, limit=100) -> dict:
    now = datetime.now(timezone.utc)
    rows = (db.query(AuditOutbox).filter(AuditOutbox.status == "pending")
            .order_by(AuditOutbox.created_at).limit(limit).all())
    delivered = failed = 0
    for row in rows:
        if row.next_retry_at and row.next_retry_at.replace(tzinfo=row.next_retry_at.tzinfo or timezone.utc) > now:
            continue
        exists = db.query(AuditLog).filter(AuditLog.detail["dedupe_key"].as_string() == row.dedupe_key).first() \
            if db.bind.dialect.name == "postgresql" else None
        if exists is None:
            # sqlite-safe dedupe: scan detail in python for small test sets
            if db.bind.dialect.name != "postgresql":
                exists = next((a for a in db.query(AuditLog).all()
                               if (a.detail or {}).get("dedupe_key") == row.dedupe_key), None)
        if exists is None:
            p = row.payload or {}
            db.add(AuditLog(actor=p.get("principal_id") or "system", action=p.get("action", ""),
                            detail={**p, "dedupe_key": row.dedupe_key}))
        row.status = "delivered"; row.delivered_at = now; delivered += 1
    db.commit()
    return {"delivered": delivered, "failed": failed}
