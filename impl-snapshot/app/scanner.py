"""P0-C1 periodic adjudication scanner (non-production entrypoint)."""
import os, time
from sqlalchemy import text
from .db import SessionLocal
from .lease import adjudicate, now_utc
from .models import LongPollSlot, RateLimitBucket
from datetime import timedelta

LOCK_KEY = 727272

def run_once(db=None):
    own = db is None
    db = db or SessionLocal()
    try:
        changed = adjudicate(db)
        db.query(LongPollSlot).filter(LongPollSlot.expires_at <= now_utc()).delete(synchronize_session=False)
        db.query(RateLimitBucket).filter(
            RateLimitBucket.bucket_start < now_utc() - timedelta(hours=2)).delete(synchronize_session=False)
        db.commit()
        return changed
    finally:
        if own: db.close()

def main():
    interval = min(30.0, max(0.2, float(os.environ.get("SCANNER_INTERVAL_SECONDS", "15"))))
    db = SessionLocal()
    if db.bind.dialect.name == "postgresql":
        got = db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar()
        db.commit()
        if not got:
            print("scanner: another instance holds lock, exiting", flush=True)
            return
    print(f"scanner: started interval={interval}", flush=True)
    while True:
        try:
            n = run_once(db)
            print(f"scanner: adjudicated={n}", flush=True)
        except Exception as e:
            db.rollback(); print(f"scanner: error {type(e).__name__}", flush=True)
        time.sleep(interval)

if __name__ == "__main__":
    main()
