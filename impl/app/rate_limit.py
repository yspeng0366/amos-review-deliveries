"""P0-C1 cross-process rate limiting + long-poll slots (slot table, no advisory lock, no hash)."""
import os, uuid
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import text
from .models import LongPollConfig, LongPollSlot, RateLimitBucket
from .lease import now_utc, aware

def claim_limit():
    return int(os.environ.get("CLAIM_RATE_LIMIT_PER_MIN", "60"))

def local_g():
    g = int(os.environ.get("LONG_POLL_GLOBAL_MAX", "16"))
    if g < 1 or g > 64:
        raise RuntimeError("LONG_POLL_GLOBAL_MAX must be 1..64")
    return g

def assert_pool_budget(pool_size=None, max_overflow=None):
    g = local_g(); r = 7
    pool_size = int(os.environ.get("DB_POOL_SIZE", "20")) if pool_size is None else pool_size
    max_overflow = int(os.environ.get("DB_MAX_OVERFLOW", "10")) if max_overflow is None else max_overflow
    if pool_size + max_overflow < g + r or pool_size < r:
        raise RuntimeError(f"pool budget violated: pool={pool_size} overflow={max_overflow} G={g} R={r}")
    return True

def check_claim_rate(db, principal_id):
    now = now_utc(); bucket = now.replace(second=0, microsecond=0)
    dialect = db.bind.dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    stmt = insert(RateLimitBucket).values(principal_id=principal_id, bucket_start=bucket, count=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=["principal_id", "bucket_start"],
        set_={"count": RateLimitBucket.count + 1}).returning(RateLimitBucket.count)
    count = db.execute(stmt).scalar()
    db.commit()
    if count > claim_limit():
        retry = 60 - now.second
        raise HTTPException(429, detail={"code": "rate_limited"}, headers={"Retry-After": str(retry)})
    return count

def ensure_config(db):
    """Atomic init + startup gate. Returns config row."""
    g = local_g()
    dialect = db.bind.dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    stmt = insert(LongPollConfig).values(id=1, active_g=g, config_epoch=1, state="active")
    stmt = stmt.on_conflict_do_nothing(index_elements=["id"])
    db.execute(stmt); db.commit()
    cfg = db.get(LongPollConfig, 1)
    if cfg.state == "draining" or cfg.active_g != g:
        raise RuntimeError(f"long-poll config mismatch: local G={g} active_g={cfg.active_g} state={cfg.state}")
    return cfg

def acquire_slots(db, principal_id, wait_seconds):
    """Atomic dual-slot acquire. Returns holder_id or raises 429."""
    holder = uuid.uuid4().hex; now = now_utc()
    expires = now + timedelta(seconds=min(wait_seconds, 25) + 10)
    try:
        if db.bind.dialect.name == "postgresql":
            cfg = db.query(LongPollConfig).filter_by(id=1).with_for_update(read=True).first()
        else:
            cfg = db.get(LongPollConfig, 1)
        if cfg is None:
            db.rollback(); ensure_config(db)
            return acquire_slots(db, principal_id, wait_seconds)
        if cfg.state != "active" or cfg.active_g != local_g():
            db.rollback()
            raise HTTPException(429, detail={"code": "long_poll_unavailable"}, headers={"Retry-After": "1"})
        # clean expired + stale epoch
        db.query(LongPollSlot).filter(
            (LongPollSlot.expires_at <= now) | (LongPollSlot.config_epoch != cfg.config_epoch)).delete(synchronize_session=False)
        got_global = got_principal = False
        dialect = db.bind.dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        for slot in range(cfg.active_g):
            stmt = insert(LongPollSlot).values(
                id=uuid.uuid4().hex, scope="global", principal_id=None, slot=slot,
                holder_id=holder, config_epoch=cfg.config_epoch, expires_at=expires)
            stmt = stmt.on_conflict_do_nothing(
                index_elements=["slot"], index_where=text("scope = 'global'")).returning(LongPollSlot.id)
            if db.execute(stmt).scalar():
                got_global = True; break
        if got_global:
            for slot in range(4):
                stmt = insert(LongPollSlot).values(
                    id=uuid.uuid4().hex, scope="principal", principal_id=principal_id, slot=slot,
                    holder_id=holder, config_epoch=cfg.config_epoch, expires_at=expires)
                stmt = stmt.on_conflict_do_nothing(
                    index_elements=["principal_id", "slot"], index_where=text("scope = 'principal'")).returning(LongPollSlot.id)
                if db.execute(stmt).scalar():
                    got_principal = True; break
        if not (got_global and got_principal):
            db.rollback()
            raise HTTPException(429, detail={"code": "long_poll_limit"}, headers={"Retry-After": "1"})
        db.commit()
        return holder
    except HTTPException:
        raise
    except Exception:
        db.rollback(); raise

def release_slots(db, holder):
    n = db.query(LongPollSlot).filter_by(holder_id=holder).delete(synchronize_session=False)
    db.commit(); return n

def renew_slots(db, holder, wait_seconds):
    expires = now_utc() + timedelta(seconds=min(wait_seconds, 25) + 10)
    n = db.query(LongPollSlot).filter_by(holder_id=holder).update({"expires_at": expires}, synchronize_session=False)
    db.commit()
    if n == 0:
        raise HTTPException(429, detail={"code": "long_poll_slot_lost"}, headers={"Retry-After": "1"})
    return n

def change_g(db, new_g, updated_by="ops", drain_timeout=60):
    """Drain-then-switch protocol. Returns new epoch. Idempotent re-run."""
    import time
    if new_g < 1 or new_g > 64:
        raise ValueError("G must be 1..64")
    cfg = db.get(LongPollConfig, 1)
    if cfg is None:
        raise RuntimeError("long_poll_config not initialized")
    if cfg.state == "active" and cfg.active_g == new_g:
        return cfg.config_epoch
    cfg.state = "draining"; cfg.pending_g = new_g; cfg.updated_by = updated_by
    db.commit()
    deadline = time.time() + drain_timeout
    while True:
        n = db.query(LongPollSlot).filter(LongPollSlot.expires_at > now_utc()).count()
        db.rollback()
        if n == 0: break
        if time.time() > deadline:
            cfg = db.get(LongPollConfig, 1)
            cfg.state = "active"; cfg.pending_g = None; db.commit()
            raise RuntimeError("drain timeout; change aborted, restored active")
        time.sleep(0.2)
    cfg = db.get(LongPollConfig, 1)
    db.query(LongPollSlot).delete(synchronize_session=False)
    cfg.active_g = new_g; cfg.pending_g = None; cfg.state = "active"
    cfg.config_epoch = (cfg.config_epoch or 1) + 1; cfg.updated_by = updated_by
    db.commit()
    return cfg.config_epoch
