"""Offline mock transport contract for Xiaodou single-account lane (Rev2).

Rev2 hard gate (r1 review XIAODOU-TRANSPORT-R1-1): task_ref is
untrusted transport output. The poll query is built with
urllib.parse.urlencode so the reference is exactly one opaque
query value (& # ? / % whitespace Unicode cannot inject extra
parameters, a fragment, or a path segment); empty, non-string,
overlong, or control-character references fail closed before any
poll request.

Derived from the reviewed Hark Stage B offline components (same
health gate, absolute deadline, durable ledger, secret boundary),
plus Xiaodou-specific identity gates from the single-account plan:
account_label pin, provider=xiaodou and product_surface=xiaodou
must be asserted by health and every poll payload; a Doubao
conversation surface or any identity conflict fails closed.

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

Rev4 hard gates (r3 review HARK-R3-1..3):
- R3-1 the ledger validates any pre-existing SQLite schema before
  every claim (exact columns, primary key, user_version, row
  sanity); a structurally valid but wrong schema fails closed.
- R3-2 one secret interface: the provider may return str or
  bytes; bytes are decoded as strict UTF-8 at the client boundary
  and the value is validated (nonempty visible ASCII) before any
  header is built. Invalid values fail closed, zero requests.
- R3-3 ledger path operations are anchored to an open directory
  fd (dir_fd-relative, O_NOFOLLOW); the ledger file identity
  (dev+inode) is re-verified around the SQLite connect/insert so
  a name swapped between check and use fails closed.

Rev5 hard gate (r4 review HARK-R4-1):
- The ledger validates the stored table DDL itself, not only
  column/index metadata: only the canonical definition (default
  conflict policy, or explicit ON CONFLICT ABORT) is accepted.
  ON CONFLICT IGNORE / REPLACE / FAIL / ROLLBACK schemas, which
  share the same table_info/index_list shape but let a duplicate
  claim succeed without IntegrityError, fail closed. As defence
  in depth the INSERT must also report exactly one changed row.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import stat
import time
import urllib.parse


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

    Rev4: all name operations are relative to an open directory
    fd; any pre-existing database schema is validated exactly
    before a claim is recorded.
    """

    SCHEMA_VERSION = 1
    _DDL = ("CREATE TABLE attempts ("
            " key_hash TEXT PRIMARY KEY,"
            " state TEXT NOT NULL)")
    _STATE = "recorded_before_dispatch"

    def __init__(self, path, expected_uid=None):
        self._path = os.fspath(path)
        self._uid = os.geteuid() if expected_uid is None else expected_uid

    def _open_dir(self):
        parent = os.path.dirname(os.path.abspath(self._path))
        if not os.path.lexists(parent):
            os.makedirs(parent, mode=0o700)
        try:
            dir_fd = os.open(parent, os.O_RDONLY
                             | getattr(os, "O_DIRECTORY", 0)
                             | getattr(os, "O_NOFOLLOW", 0))
        except OSError as exc:
            raise LedgerError(
                f"ledger_dir_open_failed:{exc.errno}") from None
        try:
            st = os.fstat(dir_fd)
            if not stat.S_ISDIR(st.st_mode):
                raise LedgerError("ledger_dir_not_plain_directory")
            if st.st_uid != self._uid:
                raise LedgerError("ledger_dir_wrong_owner")
            if stat.S_IMODE(st.st_mode) != 0o700:
                raise LedgerError("ledger_dir_mode_not_0700")
        except BaseException:
            os.close(dir_fd)
            raise
        return dir_fd

    def _open_file(self, dir_fd):
        name = os.path.basename(self._path)
        if not name or name in (".", ".."):
            raise LedgerError("ledger_bad_name")
        created = False
        try:
            fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_RDWR
                         | getattr(os, "O_NOFOLLOW", 0), 0o600,
                         dir_fd=dir_fd)
            created = True
        except FileExistsError:
            try:
                fd = os.open(name, os.O_RDWR
                             | getattr(os, "O_NOFOLLOW", 0),
                             dir_fd=dir_fd)
            except OSError as exc:
                raise LedgerError(
                    f"ledger_open_failed:{exc.errno}") from None
        except OSError as exc:
            raise LedgerError(f"ledger_create_failed:{exc.errno}") from None
        try:
            if created:
                os.fchmod(fd, 0o600)
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise LedgerError("ledger_not_plain_file")
            if st.st_uid != self._uid:
                raise LedgerError("ledger_wrong_owner")
            if stat.S_IMODE(st.st_mode) != 0o600:
                raise LedgerError("ledger_mode_not_0600")
            if not created and st.st_size == 0:
                # A pre-existing zero-byte file is corruption (or a
                # crash before first schema write), never a fresh
                # ledger: silently initialising it would drop every
                # historical key and re-send. Fail closed.
                raise LedgerError("ledger_corrupt_empty")
        except BaseException:
            os.close(fd)
            raise
        return fd, name, (st.st_dev, st.st_ino)

    def _verify_identity(self, dir_fd, name, identity):
        try:
            st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        except OSError:
            raise LedgerError("ledger_identity_changed") from None
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) \
                or (st.st_dev, st.st_ino) != identity:
            raise LedgerError("ledger_identity_changed")

    # Only these stored-DDL shapes are accepted, after whitespace /
    # case / quoting normalisation: the canonical definition with
    # the default (ABORT) conflict policy, or the same definition
    # spelling ON CONFLICT ABORT out. IGNORE / REPLACE / FAIL /
    # ROLLBACK -- and any other deviation -- fail closed, because
    # they share the table_info/index_list shape checked below yet
    # let a duplicate INSERT succeed without IntegrityError.
    _ACCEPTED_DDL = frozenset({
        "CREATE TABLE ATTEMPTS ( KEY_HASH TEXT PRIMARY KEY ,"
        " STATE TEXT NOT NULL )",
        "CREATE TABLE ATTEMPTS ( KEY_HASH TEXT PRIMARY KEY"
        " ON CONFLICT ABORT , STATE TEXT NOT NULL )",
    })

    @classmethod
    def _canonical_ddl(cls, sql):
        if not isinstance(sql, str) or not sql.strip():
            return None
        text = sql.strip().rstrip(";").strip()
        text = re.sub(r'["`\[\]]', "", text)
        text = re.sub(r"\s+", " ", text).upper()
        text = re.sub(r"\s*([(),])\s*", r" \1 ", text)
        return re.sub(r"\s+", " ", text).strip()

    def _validate_schema(self, conn):
        """Fail closed unless the DB is empty or exactly our schema.

        Runs inside BEGIN IMMEDIATE so no concurrent writer can
        swap the schema between validation and insert.
        """
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        objects = conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master"
            " WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        if not objects:
            if version != 0:
                raise LedgerError("ledger_schema_version")
            conn.execute(self._DDL)
            conn.execute(f"PRAGMA user_version={self.SCHEMA_VERSION}")
            return
        if [(row[0], row[1], row[2]) for row in objects] != \
                [("table", "attempts", "attempts")]:
            raise LedgerError("ledger_schema_objects")
        if self._canonical_ddl(objects[0][3]) not in self._ACCEPTED_DDL:
            # Covers ON CONFLICT IGNORE/REPLACE/FAIL/ROLLBACK and
            # every other non-canonical definition.
            raise LedgerError("ledger_schema_conflict_policy")
        if version not in (0, self.SCHEMA_VERSION):
            raise LedgerError("ledger_schema_version")
        cols = conn.execute("PRAGMA table_info(attempts)").fetchall()
        if cols != [(0, "key_hash", "TEXT", 0, None, 1),
                    (1, "state", "TEXT", 1, None, 0)]:
            raise LedgerError("ledger_schema_columns")
        indexes = conn.execute("PRAGMA index_list(attempts)").fetchall()
        pk_indexes = [row for row in indexes
                      if row[2] == 1 and row[3] == "pk"]
        if len(indexes) != 1 or len(pk_indexes) != 1:
            raise LedgerError("ledger_schema_pk")
        idx_cols = conn.execute(
            f"PRAGMA index_info({pk_indexes[0][1]})").fetchall()
        if [row[2] for row in idx_cols] != ["key_hash"]:
            raise LedgerError("ledger_schema_pk")
        if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise LedgerError("ledger_integrity")
        bad = conn.execute(
            "SELECT COUNT(*) FROM attempts WHERE"
            " typeof(key_hash) != 'text'"
            " OR typeof(state) != 'text'"
            " OR length(key_hash) != 64"
            " OR key_hash GLOB '*[^0-9a-f]*'"
            " OR state != ?", (self._STATE,)).fetchone()[0]
        if bad:
            raise LedgerError("ledger_schema_rows")
        if version == 0:
            # Exact-schema legacy (Rev3) ledger: stamp the version
            # inside this transaction. Wrong schema already failed
            # above regardless of version.
            conn.execute(f"PRAGMA user_version={self.SCHEMA_VERSION}")

    @staticmethod
    def _fsync_dir(dir_fd):
        try:
            os.fsync(dir_fd)
        except OSError:
            raise LedgerError("ledger_dir_fsync_failed") from None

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
        for attempt in range(40):
            try:
                return self._claim_once(key_hash)
            except LedgerError as exc:
                # A concurrent creator may have created the file
                # but not yet written the schema; that transient
                # zero-byte state resolves in milliseconds. A
                # genuinely corrupt empty ledger still fails
                # closed after the bounded wait.
                if str(exc) != "ledger_corrupt_empty" or attempt == 39:
                    raise
                time.sleep(0.05)

    def _claim_once(self, key_hash):
        dir_fd = self._open_dir()
        try:
            file_fd, name, identity = self._open_file(dir_fd)
            try:
                return self._claim_locked(dir_fd, name, identity, key_hash)
            finally:
                os.close(file_fd)
        finally:
            os.close(dir_fd)

    def _claim_locked(self, dir_fd, name, identity, key_hash):
        try:
            conn = sqlite3.connect(self._path, timeout=5.0,
                                   isolation_level=None)
        except sqlite3.Error:
            raise LedgerError("ledger_open_failed") from None
        try:
            # The name must still resolve to the exact file we
            # validated; a swap between check and connect (or
            # during the transaction) fails closed before insert.
            self._verify_identity(dir_fd, name, identity)
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA synchronous=FULL")
            if conn.execute("PRAGMA synchronous").fetchone()[0] != 2:
                raise LedgerError("ledger_synchronous_not_full")
            conn.execute("BEGIN IMMEDIATE")
            self._verify_identity(dir_fd, name, identity)
            self._validate_schema(conn)
            try:
                cursor = conn.execute(
                    "INSERT INTO attempts (key_hash, state) VALUES (?, ?)",
                    (key_hash, self._STATE))
            except sqlite3.IntegrityError:
                # Duplicate: commit (not rollback) so a legacy
                # schema-version stamp from validation persists;
                # no row was inserted by this claim.
                conn.execute("COMMIT")
                self._fsync_dir(dir_fd)
                return False
            if cursor.rowcount != 1:
                # Defence in depth: a no-op insert (e.g. an IGNORE
                # conflict policy that somehow passed validation)
                # must never be read as winning the attempt.
                raise LedgerError("ledger_insert_noop")
            self._verify_identity(dir_fd, name, identity)
            conn.execute("COMMIT")
            # synchronous=FULL fsyncs the DB/WAL, but the directory
            # entry of a newly created ledger file needs its own
            # fsync or a power loss can drop the whole ledger.
            self._fsync_dir(dir_fd)
            return True
        except LedgerError:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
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
                 ledger_path=None, health_window_s=60,
                 wall_clock=None, account_label=None):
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
        # Dual-clock deadline: monotonic alone excludes suspend
        # time, wall alone is moved by NTP. Expiry if either
        # source passes the bound; a forward wall jump therefore
        # fails closed (unknown), never extends the window.
        self._wall_clock = time.time if wall_clock is None else wall_clock
        self.account_label = account_label
        self._health_ok = False
        self._health_at = None
        self._health_wall_at = None
        self.log = []  # metadata only: event names + states, never values

    def __repr__(self):
        return "OfflineClient(<redacted>)"

    def _invalidate_health(self):
        self._health_ok = False
        self._health_at = None
        self._health_wall_at = None

    def _health_valid(self):
        if not self._health_ok or self._health_at is None:
            return False
        mono_age = self._clock() - self._health_at
        wall_age = self._wall_clock() - self._health_wall_at
        return 0 <= mono_age <= self.health_window_s \
            and 0 <= wall_age <= self.health_window_s

    def _authorization_header(self):
        """One explicit secret interface (Rev4, HARK-R3-2).

        The provider may return str or bytes (e.g. read_secret /
        read_secret_str from the secret-file component). Bytes are
        decoded as strict UTF-8 here; the value must be nonempty
        visible ASCII (no whitespace/control) and bounded. Any
        invalid type/value fails closed before a header exists,
        without leaking the value into errors or logs.
        """
        try:
            secret = self._secret_provider()
        except Exception:
            self._invalidate_health()
            raise TransportError("secret_unavailable") from None
        if isinstance(secret, (bytes, bytearray)):
            try:
                secret = bytes(secret).decode("utf-8", "strict")
            except UnicodeDecodeError:
                self._invalidate_health()
                raise TransportError("secret_invalid") from None
        if not isinstance(secret, str) or not secret \
                or len(secret) > 65536 \
                or any(not (33 <= ord(ch) <= 126) for ch in secret):
            self._invalidate_health()
            raise TransportError("secret_invalid")
        return "Bearer " + secret

    def _call(self, method, path, body=None):
        headers = {"Authorization": self._authorization_header()}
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
        ok = (payload.get("ok") is True
              and payload.get("provider") == "xiaodou"
              and payload.get("product_surface") == "xiaodou"
              and bool(self.account_label)
              and payload.get("account_label") == self.account_label)
        if ok:
            self._health_ok = True
            self._health_at = self._clock()
            self._health_wall_at = self._wall_clock()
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
                                  "account_label": self.account_label,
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
        # task_ref is untrusted transport output: reject shapes that
        # can never be a safe opaque reference before any request,
        # and encode the rest as exactly one query value below.
        if not isinstance(task_ref, str) or not task_ref \
                or len(task_ref) > 4096 \
                or any(ord(ch) < 32 or ord(ch) == 127
                       for ch in task_ref):
            self.log.append("poll:unknown")
            return {"state": "unknown", "reason": "bad_task_ref",
                    "polls": 0}
        poll_path = "/poll?" + urllib.parse.urlencode(
            {"task_ref": task_ref})
        deadline = self._clock() + self.deadline_s
        wall_deadline = self._wall_clock() + self.deadline_s

        def expired():
            return self._clock() >= deadline \
                or self._wall_clock() >= wall_deadline

        polls_done = 0
        for attempt in range(1, self.max_polls + 1):
            if expired():
                break
            try:
                payload = self._call("GET", poll_path)
            except TransportError as exc:
                polls_done = attempt
                if expired():
                    self.log.append("poll:unknown")
                    return {"state": "unknown",
                            "reason": "deadline_exceeded",
                            "polls": polls_done}
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": str(exc),
                        "polls": polls_done}
            polls_done = attempt
            if expired():
                # Slow in-flight request crossed the deadline: the
                # returned state/reply must not be accepted.
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "deadline_exceeded",
                        "polls": polls_done}
            if payload.get("task_ref") != task_ref:
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "task_ref_mismatch",
                        "polls": polls_done}
            if payload.get("provider") != "xiaodou" \
                    or payload.get("product_surface") != "xiaodou" \
                    or payload.get("account_label") != self.account_label:
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "identity_conflict",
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
