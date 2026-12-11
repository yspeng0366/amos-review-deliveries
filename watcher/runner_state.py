#!/usr/bin/env python3
"""Zero-cost runner state layer (P0, non-production, no session material).

Fills the gaps found in the 2026-12-11 inventory of the resident cloud
runner: the probe only reported logged_in/logged_out/dead/unknown, pointer
sends had no persistent processed-task ledger, and the serial lock lived
only in the older delivery watcher. This module is pure local state:

- Heartbeat: maps probe facts to online/idle/busy/login_required/
  degraded/offline and writes status atomically (tmp + os.replace).
- Dedup ledger: SQLite, keyed by (task_id, delivery_sha, review_round);
  claim -> done/failed transitions survive process restart, so a replayed
  pointer never triggers a second UI submission.
- Serial lock: non-blocking flock; a second runner instance refuses to
  run instead of submitting concurrently. Released on process death by
  the OS, so a crashed holder cannot wedge the runner.
- Recovery: a claim whose lease expired (holder crashed mid-task) is
  reclaimable exactly once via a fencing counter; a done task is never
  reclaimable.

It never reads cookies, tokens, passwords, or browser storage; login
state arrives only as the probe's coarse state string.
"""
import fcntl, json, os, sqlite3, time
from datetime import datetime, timezone
from pathlib import Path

STATES = ("online", "idle", "busy", "login_required", "degraded", "offline")


def heartbeat_state(probe_state, *, busy=False, probe_age_seconds=0,
                    stale_after_seconds=900):
    """Map coarse probe facts to the taskbook heartbeat vocabulary.

    logged_in + not busy -> idle (online is the umbrella: idle/busy are
    its refinements; callers needing plain liveness treat idle/busy as
    online). Stale probe data is degraded, never silently idle: a dead
    probe must not masquerade as a healthy runner.
    """
    if probe_age_seconds > stale_after_seconds:
        return "degraded"
    if probe_state == "logged_in":
        return "busy" if busy else "idle"
    if probe_state == "logged_out":
        return "login_required"
    if probe_state == "dead":
        return "offline"
    return "degraded"  # unknown / unrecognised probe output


def is_online(state):
    return state in ("online", "idle", "busy")


def write_heartbeat(path, state, *, detail="", current_task=None, now=None):
    if state not in STATES:
        raise ValueError(f"unknown heartbeat state: {state}")
    rec = {"ts": now or datetime.now(timezone.utc).isoformat(),
           "state": state, "online": is_online(state),
           "detail": detail, "current_task": current_task}
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    os.replace(tmp, path)  # atomic: readers never see a torn status
    return rec


class SerialLock:
    """Single-task serial lock. acquire() returns False if another live
    runner holds it; the OS releases it if the holder dies."""

    def __init__(self, path):
        self.path = Path(path)
        self._fh = None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "w")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self):
        if self._fh is not None:
            self._fh.close()  # closing releases the flock
            self._fh = None

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError("runner lock held by another instance")
        return self

    def __exit__(self, *exc):
        self.release()


class TaskLedger:
    """Persistent processed-task dedup + crash-recovery claims."""

    def __init__(self, db_path):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, timeout=30, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=30000")
        self.db.execute("""CREATE TABLE IF NOT EXISTS processed_tasks(
            task_id TEXT, delivery_sha TEXT, review_round INTEGER,
            state TEXT, fencing INTEGER, lease_until REAL,
            run_id TEXT, result_ref TEXT, last_error TEXT, updated_at TEXT,
            PRIMARY KEY(task_id, delivery_sha, review_round))""")

    def _now(self):
        return datetime.now(timezone.utc).isoformat()

    def claim(self, task_id, delivery_sha, review_round, run_id,
              lease_seconds=1800, now=None):
        """Return fencing token if this caller may submit, else None.

        None means: already done (replay, do not resend), or a live claim
        is held by another run. An expired claim (crashed holder) is
        taken over with fencing+1 so the stale holder's late finish is
        rejected.
        """
        now = time.time() if now is None else now
        key = (task_id, delivery_sha, int(review_round))
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute(
                "SELECT state,fencing,lease_until FROM processed_tasks "
                "WHERE task_id=? AND delivery_sha=? AND review_round=?",
                key).fetchone()
            if row is None:
                self.db.execute(
                    "INSERT INTO processed_tasks VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (*key, "claimed", 1, now + lease_seconds, run_id,
                     None, None, self._now()))
                self.db.execute("COMMIT")
                return 1
            state, fencing, lease_until = row
            if state == "done":
                self.db.execute("COMMIT")
                return None
            if state == "claimed" and lease_until > now:
                self.db.execute("COMMIT")
                return None
            fencing += 1  # expired claim or failed task: takeover/retry
            self.db.execute(
                "UPDATE processed_tasks SET state='claimed',fencing=?,"
                "lease_until=?,run_id=?,updated_at=? WHERE task_id=? "
                "AND delivery_sha=? AND review_round=?",
                (fencing, now + lease_seconds, run_id, self._now(), *key))
            self.db.execute("COMMIT")
            return fencing
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    def finish(self, task_id, delivery_sha, review_round, fencing,
               result_ref=None, error=None):
        """Mark done/failed; only the current fencing holder may finish."""
        state = "failed" if error else "done"
        cur = self.db.execute(
            "UPDATE processed_tasks SET state=?,result_ref=?,last_error=?,"
            "updated_at=? WHERE task_id=? AND delivery_sha=? "
            "AND review_round=? AND fencing=? AND state='claimed'",
            (state, result_ref, error, self._now(), task_id, delivery_sha,
             int(review_round), fencing))
        return cur.rowcount == 1

    def status(self, task_id, delivery_sha, review_round):
        row = self.db.execute(
            "SELECT state,fencing,run_id,result_ref,last_error "
            "FROM processed_tasks WHERE task_id=? AND delivery_sha=? "
            "AND review_round=?",
            (task_id, delivery_sha, int(review_round))).fetchone()
        if row is None:
            return None
        return dict(zip(("state", "fencing", "run_id", "result_ref",
                         "last_error"), row))
