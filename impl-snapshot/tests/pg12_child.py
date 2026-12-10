"""PG-12 child process: real audit-outbox delivery path, controlled crash point.

Modes (DATABASE_URL env points at ephemeral PG16 test DB):
  enqueue       enqueue one audit event via app.audit_outbox.enqueue and commit
                (this is the committed state a crashed deliverer would face)
  crash-deliver run the REAL deliver_pending(); Session.commit is patched so
                that, after the AuditLog INSERT has been flushed inside the
                delivery transaction, the process SIGKILLs itself before the
                outer commit can run. No cleanup, no rollback handler.
  deliver       run deliver_pending() normally (restarted deliverer / replay)
  check         print JSON {outbox_status, audit_rows} for the dedupe key
"""
import json
import os
import signal
import sys

os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper")
os.environ.setdefault("ADMIN_BOOTSTRAP_TOKEN", "test-bootstrap")

DEDUPE_KEY = "pg12-crash-recovery"


class _Ctx:
    principal_id = "pg12-principal"
    principal_type = "admin"
    correlation_id = "pg12-corr"


def main() -> int:
    mode = sys.argv[1]
    from app.db import SessionLocal, engine

    assert engine.dialect.name == "postgresql", engine.dialect.name
    db = SessionLocal()
    if mode == "enqueue":
        from app.audit_outbox import enqueue

        enqueue(db, _Ctx(), "pg12.crash", "task", "pg12-task",
                dedupe_key=DEDUPE_KEY, reason="crash-recovery-test")
        db.commit()
        print("enqueued+committed dedupe_key=" + DEDUPE_KEY, flush=True)
    elif mode == "crash-deliver":
        from sqlalchemy.orm import Session

        from app.audit_outbox import deliver_pending
        from app.models import AuditLog

        real_commit = Session.commit

        def kill_before_commit(self):
            # deliver_pending has flushed the AuditLog INSERT and updated the
            # outbox row inside this transaction; prove it, then die hard.
            n = self.query(AuditLog).filter_by(dedupe_key=DEDUPE_KEY).count()
            print(f"in-txn audit rows before kill: {n}", flush=True)
            assert n == 1, n
            os.kill(os.getpid(), signal.SIGKILL)
            raise AssertionError("unreachable")  # pragma: no cover

        Session.commit = kill_before_commit
        try:
            deliver_pending(db)
        finally:
            Session.commit = real_commit
        print("ERROR: crash-deliver returned normally", flush=True)
        return 1
    elif mode == "deliver":
        from app.audit_outbox import deliver_pending

        print("deliver_pending result:", deliver_pending(db), flush=True)
    elif mode == "check":
        from app.models import AuditLog, AuditOutbox

        row = db.query(AuditOutbox).filter_by(dedupe_key=DEDUPE_KEY).one()
        n = db.query(AuditLog).filter_by(dedupe_key=DEDUPE_KEY).count()
        print(json.dumps({"outbox_status": row.status, "audit_rows": n,
                          "attempts": row.attempts}), flush=True)
    else:
        print("unknown mode", mode)
        return 2
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
