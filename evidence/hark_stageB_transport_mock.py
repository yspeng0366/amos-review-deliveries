"""Offline mock transport contract for Hark Stage B plan review (Rev3).

No network, no real account, no real secret. The transport is an
injected in-memory callable; tests drive every failure mode locally.

Rev3 hard gates (r2 review B1-B3):
- B1 health gate is stateful: send_once refuses (zero POST) unless
  health() succeeded in this client instance within the health
  window. Any transport/auth failure invalidates the health state,
  and a send attempt consumes it (one send per health success).
- B2 poll uses an absolute monotonic deadline, re-checked after
  every transport return and before accepting any state/reply.
  Arrival at or after the deadline instant is expired
  (clock() >= deadline), so a late terminal reply is unknown,
  never succeeded.
- B3 send idempotency is durable: an attempt ledger (SQLite,
  synchronous=FULL) records the key hash in a BEGIN IMMEDIATE
  transaction before any POST. The row survives process restart
  and client reconstruction; concurrent claims for the same key
  yield exactly one POST. Ledger problems fail closed (zero POST).
  Without a configured ledger, send_once refuses (zero POST).
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import stat


class TransportError(Exception):
    pass


class LedgerError(Exception):
    pass


class AttemptLedger:
    """Durable one-attempt-per-key ledger.

    The ledger file must live in a 0700 directory owned by the
    running user; the file itself is created 0600 (O_CREAT|O_EXCL)
    and symlinks / loose permissions / wrong owner fail closed.
    Only the SHA-256 of the idempotency key is stored, never the
    marker and never any secret.
    """

    def __init__(self, path, expected_uid=None):
        self._path = os.fspath(path)
        self._uid = os.geteuid() if expected_uid is None else expected_uid

    def _check_dir(self):
        parent = os.path.dirname(os.path.abspath(self._path))
        if not os.path.lexists(parent):
            os.makedirs(parent, mode=0o700)
        st = os.lstat(parent)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise LedgerError("ledger_dir_not_plain_directory")
        if st.st_uid != self._uid:
            raise LedgerError("ledger_dir_wrong_owner")
        if stat.S_IMODE(st.st_mode) != 0o700:
            raise LedgerError("ledger_dir_mode_not_0700")
        return parent

    def _ensure_file(self):
        self._check_dir()
        try:
            fd = os.open(self._path,
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except FileExistsError:
            pass
        except OSError as exc:
            raise LedgerError(f"ledger_create_failed:{exc.errno}") from None
        else:
            os.close(fd)
        st = os.lstat(self._path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise LedgerError("ledger_not_plain_file")
        if st.st_uid != self._uid:
            raise LedgerError("ledger_wrong_owner")
        if stat.S_IMODE(st.st_mode) != 0o600:
            raise LedgerError("ledger_mode_not_0600")

    def claim(self, idempotency_key):
        """Atomically record the attempt before dispatch.

        Returns True if this caller won the single attempt for the
        key, False if the key was already recorded (duplicate).
        Raises LedgerError on any persistence problem (fail closed).
        """
        if not isinstance(idempotency_key, str) or not idempotency_key \
                or len(idempotency_key) > 256:
            raise LedgerError("bad_idempotency_key")
        key_hash = hashlib.sha256(
            idempotency_key.encode("utf-8")).hexdigest()
        self._ensure_file()
        try:
            conn = sqlite3.connect(self._path, timeout=5.0,
                                   isolation_level=None)
        except sqlite3.Error:
            raise LedgerError("ledger_open_failed") from None
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS attempts ("
                " key_hash TEXT PRIMARY KEY,"
                " state TEXT NOT NULL)")
            try:
                conn.execute(
                    "INSERT INTO attempts (key_hash, state) VALUES (?, ?)",
                    (key_hash, "recorded_before_dispatch"))
            except sqlite3.IntegrityError:
                conn.execute("ROLLBACK")
                return False
            conn.execute("COMMIT")
            return True
        except LedgerError:
            raise
        except sqlite3.Error:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise LedgerError("ledger_write_failed") from None
        finally:
            conn.close()


class OfflineClient:
    """Assumed contract (to be shape-verified read-only before any real use):
    POST /send  {marker, idempotency_key} -> {task_ref, state}
    GET  /poll?task_ref=...               -> {task_ref, state, reply?}
    GET  /health                          -> {ok: true}
    Auth carrier: Authorization header built in memory only, never logged.
    """

    def __init__(self, transport, secret_provider, clock, sleep,
                 deadline_s=180, poll_interval_s=15, max_polls=12,
                 ledger_path=None, health_window_s=60):
        self._transport = transport
        self._secret_provider = secret_provider
        self._clock = clock
        self._sleep = sleep
        self.deadline_s = deadline_s
        self.poll_interval_s = poll_interval_s
        self.max_polls = max_polls
        self.health_window_s = health_window_s
        self._ledger = (AttemptLedger(ledger_path)
                        if ledger_path is not None else None)
        self._health_ok = False
        self._health_at = None
        self.log = []  # metadata only: event names + states, never values

    def __repr__(self):
        return "OfflineClient(<redacted>)"

    def _invalidate_health(self):
        self._health_ok = False
        self._health_at = None

    def _health_valid(self):
        if not self._health_ok or self._health_at is None:
            return False
        # Valid while age <= window; older than the window is expired.
        return self._clock() - self._health_at <= self.health_window_s

    def _call(self, method, path, body=None):
        try:
            secret = self._secret_provider()
        except Exception:
            self._invalidate_health()
            raise TransportError("secret_unavailable") from None
        headers = {"Authorization": "Bearer " + secret}
        try:
            status, payload = self._transport(method, path, headers, body)
        except Exception as exc:  # connection error / timeout / lost response
            self._invalidate_health()
            raise TransportError(type(exc).__name__) from None
        if not isinstance(payload, dict) or not payload:
            self._invalidate_health()
            raise TransportError("malformed_or_empty_response")
        if status in (401, 403):
            self._invalidate_health()
            raise TransportError("auth_failed")
        if not (200 <= status < 300):
            self._invalidate_health()
            raise TransportError(f"http_{status}")
        return payload

    def health(self):
        try:
            payload = self._call("GET", "/health")
        except TransportError:
            self._invalidate_health()
            self.log.append("health:fail_closed")
            return False
        ok = payload.get("ok") is True
        if ok:
            self._health_ok = True
            self._health_at = self._clock()
            self.log.append("health:ok")
        else:
            self._invalidate_health()
            self.log.append("health:fail_closed")
        return ok

    def send_once(self, marker, idempotency_key):
        """Exactly one send attempt per key; any ambiguity -> unknown, no resend.

        Order is fail-closed at every step, each refusal issuing
        zero POST calls and not consuming the idempotency key:
        health gate -> ledger configured -> atomic ledger claim.
        Only after the claim is durably recorded is the POST issued.
        """
        if not self._health_valid():
            self._invalidate_health()
            self.log.append("send:health_not_verified")
            return {"state": "unknown", "reason": "health_not_verified"}
        if self._ledger is None:
            self.log.append("send:ledger_not_configured")
            return {"state": "unknown", "reason": "ledger_not_configured"}
        try:
            won = self._ledger.claim(idempotency_key)
        except LedgerError as exc:
            self.log.append("send:ledger_unavailable")
            return {"state": "unknown", "reason": f"ledger:{exc}"}
        if not won:
            self.log.append("send:duplicate_suppressed")
            return {"state": "unknown", "reason": "duplicate_suppressed"}
        # The attempt is durably recorded; health success is consumed
        # by this single send attempt whatever the outcome.
        self._invalidate_health()
        try:
            payload = self._call("POST", "/send",
                                 {"marker": marker,
                                  "idempotency_key": idempotency_key})
        except TransportError as exc:
            self.log.append("send:unknown")
            return {"state": "unknown", "reason": str(exc)}
        task_ref = payload.get("task_ref")
        if not isinstance(task_ref, str) or not task_ref:
            self.log.append("send:unknown")
            return {"state": "unknown", "reason": "missing_task_ref"}
        self.log.append("send:accepted")
        return {"state": "accepted", "task_ref": task_ref}

    def poll_until(self, task_ref, marker):
        """Read-only polling against an absolute monotonic deadline.

        Deadline semantics: deadline = start + deadline_s; a result
        is acceptable only if it arrives strictly before the
        deadline instant. clock() >= deadline is expired, checked
        before each request and again after every transport return,
        before any state/reply is accepted. A terminal reply that
        arrives at/after the deadline yields unknown, never
        succeeded.
        """
        deadline = self._clock() + self.deadline_s
        polls_done = 0
        for attempt in range(1, self.max_polls + 1):
            if self._clock() >= deadline:
                break
            try:
                payload = self._call("GET", f"/poll?task_ref={task_ref}")
            except TransportError as exc:
                polls_done = attempt
                if self._clock() >= deadline:
                    self.log.append("poll:unknown")
                    return {"state": "unknown",
                            "reason": "deadline_exceeded",
                            "polls": polls_done}
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": str(exc),
                        "polls": polls_done}
            polls_done = attempt
            if self._clock() >= deadline:
                # Slow in-flight request crossed the deadline: the
                # returned state/reply must not be accepted.
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "deadline_exceeded",
                        "polls": polls_done}
            if payload.get("task_ref") != task_ref:
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "task_ref_mismatch",
                        "polls": polls_done}
            state = payload.get("state")
            if state == "terminal":
                reply = payload.get("reply")
                if reply == marker:
                    self.log.append("poll:succeeded")
                    return {"state": "succeeded", "polls": polls_done}
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "reply_mismatch",
                        "polls": polls_done}
            if state not in ("queued", "running"):
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "bad_state",
                        "polls": polls_done}
            if attempt < self.max_polls:
                remaining = deadline - self._clock()
                if remaining <= 0:
                    break
                self._sleep(min(self.poll_interval_s, remaining))
        self.log.append("poll:unknown")
        return {"state": "unknown", "reason": "deadline_or_poll_limit",
                "polls": polls_done}
