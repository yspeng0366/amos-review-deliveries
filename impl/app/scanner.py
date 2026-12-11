"""P0-C1 periodic adjudication scanner (non-production entrypoint)."""
import os, time
from sqlalchemy import text
from .db import SessionLocal, engine
from .lease import adjudicate, now_utc
from .models import LongPollSlot, RateLimitBucket
from datetime import timedelta

LOCK_KEY = 727272

def run_once(db=None):
    own = db is None
    db = db or SessionLocal()
    try:
        changed = adjudicate(db)
        _barrier = os.environ.get("AMOS_TEST_SCANNER_BARRIER_FILE")
        if _barrier and changed:
            # Test-only deterministic crash boundary: target rows locked and
            # transition flushed, transaction NOT yet committed.
            with open(_barrier, "w") as f: f.write(str(changed))
            time.sleep(60)
        db.query(LongPollSlot).filter(LongPollSlot.expires_at <= now_utc()).delete(synchronize_session=False)
        db.query(RateLimitBucket).filter(
            RateLimitBucket.bucket_start < now_utc() - timedelta(hours=2)).delete(synchronize_session=False)
        db.commit()
        return changed
    finally:
        if own: db.close()

def main():
    interval = min(30.0, max(0.2, float(os.environ.get("SCANNER_INTERVAL_SECONDS", "15"))))
    lock_conn = None
    if engine.dialect.name == "postgresql":
        # Dedicated connection pinned for process lifetime: session-level
        # advisory lock belongs to this physical connection, never pooled.
        lock_conn = engine.connect()
        got = lock_conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar()
        lock_conn.commit()
        if not got:
            print("scanner: another instance holds lock, exiting", flush=True)
            lock_conn.close()
            return
    print(f"scanner: started interval={interval}", flush=True)
    try:
        while True:
            try:
                n = run_once()
                print(f"scanner: adjudicated={n}", flush=True)
            except Exception as e:
                print(f"scanner: error {type(e).__name__}", flush=True)
            time.sleep(interval)
    finally:
        if lock_conn is not None:
            try:
                lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
                lock_conn.commit()
            finally:
                lock_conn.close()

if __name__ == "__main__":
    main()
