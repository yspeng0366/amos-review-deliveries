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
- Submission lifecycle (Rev2 B-1, fail closed): every claim carries a
  persisted phase -- claimed_not_submitted -> submission_started ->
  submitted -> replied -> done, or submission_unknown. The runner MUST
  persist mark_submission_started() BEFORE clicking send; only a claim
  provably still in claimed_not_submitted may be auto-taken-over after
  lease expiry. A crash at/after submission_started becomes
  SUBMISSION_UNKNOWN (manual check, never auto-resend); submitted/replied
  are likewise never re-claimed for a fresh submission.
- Retry gates (Rev2 B-2): failures persist error_code/retryable/attempt/
  next_retry_at; claim only retries a pre-submission failure that is
  retryable, attempt < MAX_ATTEMPT (5, per pointer contract) and past
  its backoff. Unclassified errors fail closed (not retryable).
- Lease fencing (Rev2 B-3): finish() and every mark_*() atomically
  require fencing match AND lease_until > now; an expired owner cannot
  write even if nobody took over yet.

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


# Pointer-contract error taxonomy (channel/validate_pointer.py ERROR_CODES):
# code -> retryable-by-default. Kept in sync by hand; this module must not
# import the channel lane. Unknown codes fail closed (not retryable).
ERROR_RETRYABLE = {
    "SCHEMA_INVALID": False, "SHA_NOT_FOUND": False, "SHA_MISMATCH": False,
    "PATH_NOT_ALLOWED": False, "POINTER_TOO_LARGE": False,
    "ARTIFACT_TOO_LARGE": False, "DUPLICATE_TASK": False,
    "LOGIN_REQUIRED": True, "UI_TIMEOUT": True,
    "UI_STRUCTURE_CHANGED": True, "SUBMISSION_UNKNOWN": False,
    "GITHUB_READ_FAILED": True, "GITHUB_WRITE_FAILED": True,
    "RESULT_MISMATCH": False, "WATCHER_OFFLINE": True, "INTERNAL": True,
}

MAX_ATTEMPT = 5  # contract: retry only while attempt < MAX_ATTEMPT
PHASES = ("claimed_not_submitted", "submission_started", "submitted",
          "replied", "done", "submission_unknown", "legacy_unknown")

# Columns added in Rev2; migrated into pre-Rev2 DBs re-entrantly.
_NEW_COLUMNS = {"phase": "TEXT", "error_code": "TEXT",
                "retryable": "INTEGER", "attempt": "INTEGER",
                "next_retry_at": "REAL"}


class TaskLedger:
    """Persistent processed-task dedup + crash-recovery claims.

    Lifecycle: claim() -> claimed_not_submitted; the runner persists
    mark_submission_started() BEFORE the UI click, mark_submitted() once
    the UI confirms, mark_replied() when the reply lands, then finish().
    If the outcome of a started submission cannot be confirmed (crash,
    lost response), the row becomes submission_unknown /
    SUBMISSION_UNKNOWN and claim() will never hand it out again --
    manual UI check, then a new review_round (contract rule).
    """

    def __init__(self, db_path, *, max_attempt=MAX_ATTEMPT,
                 backoff_base_seconds=30, backoff_cap_seconds=900):
        self.max_attempt = max_attempt
        self.backoff_base = backoff_base_seconds
        self.backoff_cap = backoff_cap_seconds
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, timeout=30, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=30000")
        self._migrate()

    def _migrate(self):
        """Create/upgrade schema. Re-entrant and race-safe (C-1 lesson):
        the whole check-and-ALTER runs under BEGIN IMMEDIATE, so concurrent
        first upgrades serialize on the write lock and later openers
        re-read table_info and see the columns already present."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("""CREATE TABLE IF NOT EXISTS processed_tasks(
                task_id TEXT, delivery_sha TEXT, review_round INTEGER,
                state TEXT, fencing INTEGER, lease_until REAL,
                run_id TEXT, result_ref TEXT, last_error TEXT,
                updated_at TEXT, phase TEXT, error_code TEXT,
                retryable INTEGER, attempt INTEGER, next_retry_at REAL,
                PRIMARY KEY(task_id, delivery_sha, review_round))""")
            cols = {r[1] for r in
                    self.db.execute("PRAGMA table_info(processed_tasks)")}
            for name, decl in _NEW_COLUMNS.items():
                if name not in cols:
                    self.db.execute(
                        f"ALTER TABLE processed_tasks ADD COLUMN {name} {decl}")
            # Legacy rows have no phase proof. done is provably terminal;
            # claimed/failed might already have been submitted, so they
            # fail closed as legacy_unknown and are never auto-claimed.
            self.db.execute(
                "UPDATE processed_tasks SET phase=CASE WHEN state='done' "
                "THEN 'done' ELSE 'legacy_unknown' END WHERE phase IS NULL")
            self.db.execute(
                "UPDATE processed_tasks SET attempt=1 WHERE attempt IS NULL")
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    def _now(self):
        return datetime.now(timezone.utc).isoformat()

    def _backoff(self, attempt):
        return min(self.backoff_base * 2 ** max(attempt - 1, 0),
                   self.backoff_cap)

    def claim(self, task_id, delivery_sha, review_round, run_id,
              lease_seconds=1800, now=None):
        """Return fencing token if this caller may (re)submit, else None.

        None means do NOT submit: already done, a live claim is held, the
        previous attempt may have reached the UI (submission_started /
        submitted / replied / unknown / legacy), the failure is not
        retryable, the attempt budget is exhausted, or backoff has not
        elapsed. Takeover is only for a provably-unsubmitted claim
        (claimed_not_submitted, lease expired) or a retryable
        pre-submission failure past its backoff; either way fencing+1
        and attempt+1. An expired submission_started claim is converted
        to SUBMISSION_UNKNOWN in place (auditable, fail closed).
        """
        now = time.time() if now is None else now
        key = (task_id, delivery_sha, int(review_round))
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute(
                "SELECT state,fencing,lease_until,phase,error_code,"
                "retryable,attempt,next_retry_at FROM processed_tasks "
                "WHERE task_id=? AND delivery_sha=? AND review_round=?",
                key).fetchone()
            if row is None:
                self.db.execute(
                    "INSERT INTO processed_tasks(task_id,delivery_sha,"
                    "review_round,state,fencing,lease_until,run_id,"
                    "result_ref,last_error,updated_at,phase,error_code,"
                    "retryable,attempt,next_retry_at) "
                    "VALUES(?,?,?,'claimed',1,?,?,NULL,NULL,?,"
                    "'claimed_not_submitted',NULL,NULL,1,NULL)",
                    (*key, now + lease_seconds, run_id, self._now()))
                self.db.execute("COMMIT")
                return 1
            (state, fencing, lease_until, phase, error_code,
             retryable, attempt, next_retry_at) = row
            attempt = attempt or 0
            takeover = False
            if state == "claimed" and lease_until <= now:
                if phase == "submission_started":
                    # Click may have happened; outcome unknowable here.
                    self.db.execute(
                        "UPDATE processed_tasks SET state='failed',"
                        "phase='submission_unknown',"
                        "error_code='SUBMISSION_UNKNOWN',retryable=0,"
                        "next_retry_at=NULL,last_error=COALESCE(last_error,"
                        "'lease expired after submission_started'),"
                        "updated_at=? WHERE task_id=? AND delivery_sha=? "
                        "AND review_round=? AND fencing=?",
                        (self._now(), *key, fencing))
                elif phase == "claimed_not_submitted" \
                        and attempt < self.max_attempt:
                    takeover = True
            elif state == "failed" and phase == "claimed_not_submitted" \
                    and retryable and error_code != "SUBMISSION_UNKNOWN" \
                    and attempt < self.max_attempt \
                    and (next_retry_at is None or next_retry_at <= now):
                takeover = True
            if not takeover:
                self.db.execute("COMMIT")
                return None
            fencing += 1
            self.db.execute(
                "UPDATE processed_tasks SET state='claimed',"
                "phase='claimed_not_submitted',fencing=?,lease_until=?,"
                "run_id=?,attempt=?,error_code=NULL,retryable=NULL,"
                "next_retry_at=NULL,last_error=NULL,updated_at=? "
                "WHERE task_id=? AND delivery_sha=? AND review_round=?",
                (fencing, now + lease_seconds, run_id, attempt + 1,
                 self._now(), *key))
            self.db.execute("COMMIT")
            return fencing
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    def _transition(self, task_id, delivery_sha, review_round, fencing,
                    from_phase, to_phase, now):
        """Atomic stage write: current fencing holder, live lease only."""
        now = time.time() if now is None else now
        cur = self.db.execute(
            "UPDATE processed_tasks SET phase=?,updated_at=? "
            "WHERE task_id=? AND delivery_sha=? AND review_round=? "
            "AND fencing=? AND state='claimed' AND phase=? "
            "AND lease_until>?",
            (to_phase, self._now(), task_id, delivery_sha,
             int(review_round), fencing, from_phase, now))
        return cur.rowcount == 1

    def mark_submission_started(self, task_id, delivery_sha, review_round,
                                fencing, now=None):
        """Persist BEFORE clicking send. If this returns False, do not
        click: the claim is no longer provably ours."""
        return self._transition(task_id, delivery_sha, review_round, fencing,
                                "claimed_not_submitted", "submission_started",
                                now)

    def mark_submitted(self, task_id, delivery_sha, review_round, fencing,
                       now=None):
        return self._transition(task_id, delivery_sha, review_round, fencing,
                                "submission_started", "submitted", now)

    def mark_replied(self, task_id, delivery_sha, review_round, fencing,
                     now=None):
        return self._transition(task_id, delivery_sha, review_round, fencing,
                                "submitted", "replied", now)

    def mark_submission_unknown(self, task_id, delivery_sha, review_round,
                                fencing, error=None, now=None):
        """Response lost / outcome unconfirmable after submission started.
        Terminal for automation: SUBMISSION_UNKNOWN, never auto-resend."""
        now = time.time() if now is None else now
        cur = self.db.execute(
            "UPDATE processed_tasks SET state='failed',"
            "phase='submission_unknown',error_code='SUBMISSION_UNKNOWN',"
            "retryable=0,next_retry_at=NULL,last_error=?,updated_at=? "
            "WHERE task_id=? AND delivery_sha=? AND review_round=? "
            "AND fencing=? AND state='claimed' "
            "AND phase='submission_started' AND lease_until>?",
            (error or "submission outcome unknown", self._now(), task_id,
             delivery_sha, int(review_round), fencing, now))
        return cur.rowcount == 1

    def renew_lease(self, task_id, delivery_sha, review_round, fencing,
                    lease_seconds=1800, now=None):
        """Extend a live claim (e.g. while awaiting reply). An already
        expired lease cannot be renewed -- the phase gates decide."""
        now = time.time() if now is None else now
        cur = self.db.execute(
            "UPDATE processed_tasks SET lease_until=?,updated_at=? "
            "WHERE task_id=? AND delivery_sha=? AND review_round=? "
            "AND fencing=? AND state='claimed' AND lease_until>?",
            (now + lease_seconds, self._now(), task_id, delivery_sha,
             int(review_round), fencing, now))
        return cur.rowcount == 1

    def finish(self, task_id, delivery_sha, review_round, fencing,
               result_ref=None, error=None, error_code=None, retryable=None,
               now=None, backoff_seconds=None):
        """Mark done/failed; only the current fencing holder with a live
        lease (lease_until > now, checked atomically) may finish.

        Success finish is only legal from phase=replied (Rev3 B-4):
        claimed_not_submitted/submission_started/submitted return False
        with state unchanged, never bypassing UI reply confirmation.
        Failure classification: error_code defaults from a legacy
        error="ui_timeout"-style string; the taxonomy is the retry ceiling
        (Rev3 B-5): explicit retryable=False may tighten, retryable=True
        may never widen a non-retryable/unknown code; SUBMISSION_UNKNOWN
        is never retryable.
        A failure reported while phase=submission_started is coerced to
        SUBMISSION_UNKNOWN (outcome unconfirmed); a failure after
        submitted/replied keeps its code but is never auto-reclaimed,
        since re-claiming would resubmit. Retryable pre-submission
        failures persist next_retry_at = now + backoff(attempt).
        """
        now = time.time() if now is None else now
        key = (task_id, delivery_sha, int(review_round))
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute(
                "SELECT phase,attempt FROM processed_tasks WHERE task_id=? "
                "AND delivery_sha=? AND review_round=? AND fencing=? "
                "AND state='claimed' AND lease_until>?",
                (*key, fencing, now)).fetchone()
            if row is None:
                self.db.execute("COMMIT")
                return False
            phase, attempt = row[0], row[1] or 1
            if not error and not error_code:
                if phase != "replied":
                    self.db.execute("COMMIT")
                    return False
                cur = self.db.execute(
                    "UPDATE processed_tasks SET state='done',phase='done',"
                    "result_ref=?,last_error=NULL,error_code=NULL,"
                    "retryable=NULL,next_retry_at=NULL,updated_at=? "
                    "WHERE task_id=? AND delivery_sha=? AND review_round=? "
                    "AND fencing=? AND state='claimed' AND phase='replied' "
                    "AND lease_until>?",
                    (result_ref, self._now(), *key, fencing, now))
                self.db.execute("COMMIT")
                return cur.rowcount == 1
            code = (error_code or (error or "")).strip().upper() \
                .replace("-", "_").replace(" ", "_")
            if code not in ERROR_RETRYABLE and not error_code:
                code = "INTERNAL"
            if phase == "submission_started" or code == "SUBMISSION_UNKNOWN":
                new_phase, code, retry = "submission_unknown", \
                    "SUBMISSION_UNKNOWN", False
            elif phase in ("submitted", "replied"):
                new_phase, retry = phase, False  # already sent: no re-claim
            else:  # claimed_not_submitted: provably never sent
                new_phase = phase
                retry = ERROR_RETRYABLE.get(code, False) and \
                    (True if retryable is None else bool(retryable))
            next_retry = None
            if retry:
                wait = self._backoff(attempt) if backoff_seconds is None \
                    else backoff_seconds
                next_retry = now + wait
            self.db.execute(
                "UPDATE processed_tasks SET state='failed',phase=?,"
                "result_ref=?,last_error=?,error_code=?,retryable=?,"
                "next_retry_at=?,updated_at=? WHERE task_id=? "
                "AND delivery_sha=? AND review_round=?",
                (new_phase, result_ref, error or code, code,
                 1 if retry else 0, next_retry, self._now(), *key))
            self.db.execute("COMMIT")
            return True
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    def status(self, task_id, delivery_sha, review_round):
        row = self.db.execute(
            "SELECT state,fencing,run_id,result_ref,last_error,phase,"
            "error_code,retryable,attempt,next_retry_at,lease_until "
            "FROM processed_tasks WHERE task_id=? AND delivery_sha=? "
            "AND review_round=?",
            (task_id, delivery_sha, int(review_round))).fetchone()
        if row is None:
            return None
        st = dict(zip(("state", "fencing", "run_id", "result_ref",
                       "last_error", "phase", "error_code", "retryable",
                       "attempt", "next_retry_at", "lease_until"), row))
        if st["retryable"] is not None:
            st["retryable"] = bool(st["retryable"])
        return st
