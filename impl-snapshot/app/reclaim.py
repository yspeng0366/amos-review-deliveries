"""P0-C2 orphan reclaim ledger protocol (scheme §5.3).

Discovery -> intent+outbox same txn -> claim (generation fencing,
heartbeat, unexpired-lease conditional result) -> subprocess external
call with hard timeout -> conditional result + audit exactly once.
Lease clock: DB clock_timestamp() on PG; CURRENT_TIMESTAMP on SQLite.
Manual CLI/function only; no resident scheduling.
"""
import hashlib, multiprocessing as mp, os, threading, time, uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import text
from .models import Artifact, ArtifactReclaimOp
from .audit_outbox import enqueue
from .storage import StorageConfigError, StorageRetryableError

class SysCtx:
    principal_id = None; principal_type = "system"; correlation_id = "reclaim"

def _clock(db):
    return "clock_timestamp()" if db.bind.dialect.name == "postgresql" else "CURRENT_TIMESTAMP"

def _now(db):
    v = db.execute(text(f"SELECT {_clock(db)}")).scalar()
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)

def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)

# --- claim / heartbeat / result fencing (C2-R10/R11) ---
def claim_op(db, op_id, worker, lease_seconds=60):
    """Conditional claim; returns generation or None. Commits."""
    clk = _clock(db)
    row = db.execute(text(
        f"UPDATE artifact_reclaim_ops SET claimed_by=:w, "
        f"claim_generation=claim_generation+1, claimed_at={clk}, "
        f"claim_expires_at={clk} + (:lease || ' seconds')::interval, attempts=attempts+1, "
        f"updated_at={clk} WHERE op_id=:id AND status IN ('pending','retryable') "
        f"AND (status='pending' OR next_retry_at IS NULL OR next_retry_at<={clk}) "
        f"AND (claim_expires_at IS NULL OR claim_expires_at<={clk}) "
        f"RETURNING claim_generation" if db.bind.dialect.name == "postgresql" else
        f"UPDATE artifact_reclaim_ops SET claimed_by=:w, "
        f"claim_generation=claim_generation+1, claimed_at={clk}, "
        f"claim_expires_at=datetime({clk}, '+' || :lease || ' seconds'), attempts=attempts+1, "
        f"updated_at={clk} WHERE op_id=:id AND status IN ('pending','retryable') "
        f"AND (status='pending' OR next_retry_at IS NULL OR next_retry_at<={clk}) "
        f"AND (claim_expires_at IS NULL OR claim_expires_at<={clk}) "
        f"RETURNING claim_generation"),
        {"w": worker, "id": op_id, "lease": str(int(lease_seconds))}).scalar()
    db.commit()
    return row

def heartbeat(db, op_id, worker, generation, lease_seconds=60):
    clk = _clock(db)
    if db.bind.dialect.name == "postgresql":
        sql = (f"UPDATE artifact_reclaim_ops SET claim_expires_at={clk} + "
               f"(:lease || ' seconds')::interval WHERE op_id=:id AND claimed_by=:w "
               f"AND claim_generation=:g AND status IN ('pending','retryable') "
               f"AND claim_expires_at > {clk}")
    else:
        sql = (f"UPDATE artifact_reclaim_ops SET claim_expires_at="
               f"datetime({clk}, '+' || :lease || ' seconds') WHERE op_id=:id AND claimed_by=:w "
               f"AND claim_generation=:g AND status IN ('pending','retryable') "
               f"AND claim_expires_at > {clk}")
    rc = db.execute(text(sql), {"id": op_id, "w": worker, "g": generation,
                                "lease": str(int(lease_seconds))}).rowcount
    db.commit()
    return rc

def settle_op(db, op_id, worker, generation, new_status, ctx=None,
              last_error=None, next_retry_at=None, outcome_detail=None):
    """Conditional result + audit same txn; rowcount 0 => discarded, no audit."""
    clk = _clock(db)
    sets = "status=:st, updated_at=" + clk
    params = {"id": op_id, "w": worker, "g": generation, "st": new_status}
    if new_status == "completed":
        sets += ", completed_at=" + clk
    if last_error is not None:
        sets += ", last_error=:le"; params["le"] = last_error[:300]
    if next_retry_at is not None:
        sets += ", next_retry_at=:nr"; params["nr"] = next_retry_at
    rc = db.execute(text(
        f"UPDATE artifact_reclaim_ops SET {sets} WHERE op_id=:id AND claimed_by=:w "
        f"AND claim_generation=:g AND status IN ('pending','retryable') "
        f"AND claim_expires_at > {clk}"), params).rowcount
    if rc != 1:
        db.rollback(); return 0
    op = db.get(ArtifactReclaimOp, op_id)
    action = ("artifact.orphan_reclaim.completed" if new_status in ("completed", "cancelled_ref_found")
              else "artifact.orphan_reclaim.failed")
    enqueue(db, ctx or SysCtx(), action, "artifact_reclaim_op", op_id,
            "success" if new_status != "retryable" else "failed",
            f"{op.op_type}:gen{generation}:{outcome_detail or new_status}")
    db.commit()
    return 1

def _external_child(storage, op_type, key, upload_id, q):
    try:
        if op_type == "object_delete":
            storage.delete(key); q.put(("completed", "deleted"))
        else:
            q.put(("completed", storage.abort_multipart(key, upload_id)))
    except StorageConfigError as e:
        q.put(("retryable_config", type(e).__name__))
    except StorageRetryableError as e:
        q.put(("retryable", type(e).__name__))
    except Exception as e:
        q.put(("retryable", type(e).__name__))

def execute_external(storage, op, hard_timeout=20.0):
    """External call in forked subprocess; SIGKILL on hard timeout.
    Injected-transport (test fake) storage runs in a thread instead:
    forking would copy fake state and lose effects."""
    if getattr(storage, "_transport", None) is not None:
        import queue as _q
        q = _q.Queue()
        t = threading.Thread(target=_external_child,
                             args=(storage, op.op_type, op.storage_key, op.upload_id, q),
                             daemon=True)
        t.start(); t.join(hard_timeout)
        if t.is_alive():
            return "retryable", "hard_timeout"
        try:
            return q.get_nowait()
        except Exception:
            return "retryable", "child_no_result"
    ctx = mp.get_context("fork")
    q = ctx.Queue()
    p = ctx.Process(target=_external_child,
                    args=(storage, op.op_type, op.storage_key, op.upload_id, q), daemon=True)
    p.start(); p.join(hard_timeout)
    if p.is_alive():
        p.kill(); p.join(5)
        return "retryable", "hard_timeout"
    try:
        return q.get_nowait()
    except Exception:
        return "retryable", f"child_exit_{p.exitcode}"

def run_reclaim(db, storage, prefix="", min_age_seconds=3600, worker=None,
                hard_timeout=20.0, lease_seconds=60, heartbeat_seconds=15.0,
                page_limit=500, ctx=None):
    """One reclaim round. Returns report dict. Fail-closed on enum/DB errors."""
    worker = worker or uuid.uuid4().hex
    rep = {"objects_seen": 0, "multipart_seen": 0, "candidates": 0, "intents": 0,
           "deleted": 0, "aborted": 0, "already_gone": 0, "failed_retryable": 0,
           "config_errors": 0, "cancelled_ref_found": 0, "skipped_young": 0,
           "incomplete": False}
    # 1. discovery: exhaust both enumerations before any execution
    objects, multiparts = [], []
    try:
        cursor = None
        while True:
            page, cursor = storage.list_keys(prefix, cursor, page_limit)
            objects += page
            if not cursor: break
        cursor = None
        while True:
            page, cursor = storage.list_incomplete_multipart(prefix, cursor, page_limit)
            multiparts += page
            if not cursor: break
        db_now = _now(db)
        refs = {r[0] for r in db.query(Artifact.storage_key)
                .filter(Artifact.storage_key.isnot(None)).all()}
        db.rollback()
    except Exception as e:
        db.rollback()
        rep["incomplete"] = True; rep["error"] = type(e).__name__
        try:
            enqueue(db, ctx or SysCtx(), "artifact.orphan_reclaim.failed",
                    "artifact_reclaim_op", None, "failed", "enumeration_failed")
            db.commit()
        except Exception:
            db.rollback()
        return rep
    rep["objects_seen"] = len(objects); rep["multipart_seen"] = len(multiparts)
    cutoff = db_now - timedelta(seconds=min_age_seconds)
    cands = []
    for o in objects:
        if o["key"] in refs: continue
        lm = _aware(o.get("last_modified"))
        if lm is None or lm > cutoff:
            rep["skipped_young"] += 1; continue
        cands.append(("object_delete", o["key"], None, None, o.get("size_bytes"), lm))
    for m in multiparts:
        ini = _aware(m.get("initiated_at"))
        if ini is None or ini > cutoff:
            rep["skipped_young"] += 1; continue
        cands.append(("multipart_abort", m["key"], m["upload_id"], ini, None, None))
    rep["candidates"] = len(cands)
    # also resume previously-ledgered pending ops not rediscovered
    existing = db.query(ArtifactReclaimOp).filter(
        ArtifactReclaimOp.status.in_(("pending", "retryable"))).all()
    db.rollback()
    op_ids = [o.op_id for o in existing]
    # 2. intent + audit same txn (hard precondition)
    for op_type, key, upload_id, initiated, size, lm in cands:
        op = ArtifactReclaimOp(
            op_type=op_type, storage_key=key,
            key_sha256=hashlib.sha256(key.encode()).hexdigest(),
            upload_id=upload_id, initiated_at=initiated, size_bytes=size,
            last_modified=lm, candidate_confirmed_at=db_now, status="pending")
        db.add(op)
        try:
            db.flush()
            enqueue(db, ctx or SysCtx(), "artifact.orphan_reclaim.intent",
                    "artifact_reclaim_op", op.op_id, "success", op_type)
            db.commit()
            rep["intents"] += 1; op_ids.append(op.op_id)
        except Exception:
            db.rollback()  # unique conflict = already in flight; or audit fail = no exec
    # 3-4. claim, recheck ref, execute, settle
    for op_id in dict.fromkeys(op_ids):
        gen = claim_op(db, op_id, worker, lease_seconds)
        if gen is None: continue
        op = db.get(ArtifactReclaimOp, op_id); db.rollback()
        # reference recheck before external call
        ref = db.query(Artifact).filter_by(storage_key=op.storage_key).first()
        db.rollback()
        if ref is not None:
            if settle_op(db, op_id, worker, gen, "cancelled_ref_found", ctx):
                rep["cancelled_ref_found"] += 1
            continue
        stop_hb = threading.Event()
        def _hb():
            from .db import SessionLocal
            while not stop_hb.wait(heartbeat_seconds):
                s = SessionLocal()
                try:
                    if heartbeat(s, op_id, worker, gen, lease_seconds) == 0:
                        break
                except Exception:
                    break
                finally:
                    s.close()
        hb = threading.Thread(target=_hb, daemon=True); hb.start()
        try:
            status, detail = execute_external(storage, op, hard_timeout)
        finally:
            stop_hb.set()
        if status == "completed":
            if settle_op(db, op_id, worker, gen, "completed", ctx, outcome_detail=detail):
                if op.op_type == "object_delete": rep["deleted"] += 1
                elif detail == "already_gone": rep["already_gone"] += 1
                else: rep["aborted"] += 1
        else:
            attempts = (op.attempts or 0) + 1
            nxt = _now(db) + timedelta(minutes=min(2 ** attempts, 60))
            db.rollback()
            if settle_op(db, op_id, worker, gen, "retryable", ctx,
                         last_error=detail, next_retry_at=nxt, outcome_detail=detail):
                rep["failed_retryable"] += 1
                if status == "retryable_config": rep["config_errors"] += 1
    return rep

if __name__ == "__main__":  # manual CLI
    import json
    from .db import SessionLocal
    from .artifacts import _default_storage
    s = SessionLocal()
    print(json.dumps(run_reclaim(s, _default_storage()), default=str))
