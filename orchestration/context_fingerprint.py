#!/usr/bin/env python3
"""AMOS P1-A: context fingerprint deduplication (Mock / offline).

Inventory note (2026-12-11): the delivery repo has no shared-context /
role / skills prompt assembly today. The only prompt construction is
``watcher/watcher_auto.py:build_pointer_text`` (a minimal review
pointer) and ``watcher/send_pointer.py`` sends that text verbatim.
This module is therefore a new, standalone building block under
``orchestration/``; it does not rewrite or hook into the existing
channel/watcher path, touches no real account, and changes no
production behaviour. Callers opt in explicitly.

Design
------
* A *context bundle* is a plain mapping with the sections
  ``shared_context``, ``role``, ``skills``, ``task_summary`` and
  ``version`` (version metadata, must carry ``context_revision``).
* Normalisation: Unicode NFC, CRLF/CR -> LF, per-line trailing
  whitespace stripped, outer whitespace stripped; mapping keys are
  sorted in the canonical form; ``skills`` is treated as a set
  (normalised, de-duplicated, sorted). Other lists keep their order.
* Fingerprint: ``sha256("amos-context-fingerprint/v1\\n" +
  canonical_json)`` where canonical JSON uses sorted keys, tight
  separators and UTF-8. Same normalised input -> same fingerprint;
  any change to role/skills/context/task summary/version metadata
  (including ``context_revision``) -> new fingerprint.
* Ledger: SQLite, one row per (task_id, agent_id, context_revision)
  storing only hashes (fingerprint + per-section hashes + a record
  checksum). No context content and no credentials are stored.
* Decisions (``plan``):
    - ``reference``   -- latest delivered record for this task+agent
      has the identical fingerprint: reference it, send nothing.
    - ``incremental`` -- a verified previous record exists but the
      fingerprint changed: payload carries only the changed
      sections plus the new fingerprint / previous fingerprint.
    - ``full``        -- *definitely* no history (ledger file absent,
      valid empty ledger -- application schema present, no rows --
      or no rows for this task+agent): full snapshot.
  Records are keyed by task + agent, so identical context is never
  reused across tasks or agents.
* History that exists but cannot be judged -- corrupt/unreadable
  ledger, malformed record, checksum/hash mismatch, foreign schema,
  or an existing ledger file with no application schema at all
  (zero-byte/truncated, empty SQLite, interrupted initialisation;
  Rev3 P1-A-R2-1) -- is *indeterminate*, not "no history":
  ``plan``/``deliver``
  raise :class:`HistoryIndeterminateError` and never auto-resend,
  because a previous delivery may already have landed. The only
  unlock is operator-confirmed ``discard_untrusted_history`` after
  external confirmation that a full resend is safe.
* Send-vs-ledger window (Rev2): ``deliver`` persists an
  intent/attempt row with a stable idempotency key *before* calling
  ``send_fn`` (if that write fails, ``send_fn`` is never called),
  then commits the delivered record and the attempt state in one
  SQLite transaction after ``send_fn`` returns. The key is derived
  from task+agent+fingerprint+previous fingerprint+previous key,
  so retries of the same logical delivery reuse it while a later
  re-delivery after intervening deliveries gets a fresh key;
  ``render_prompt`` carries it for receiver-side dedup.
    - ``send_fn`` raising :class:`SendNotDeliveredError` declares
      definite non-delivery: the attempt is marked ``not_sent``
      and automatic retry is allowed.
    - Any other ``send_fn`` exception, or a ledger write failure
      after ``send_fn`` returned, is outcome-unknown: the attempt
      is persisted as ``delivery_unknown`` (best effort -- a
      leftover ``intent`` row blocks identically, e.g. after a
      process crash between send and ledger commit) and
      :class:`DeliveryUnknownError` is raised. Automatic resend is
      blocked for that task+agent until ``reconcile`` confirms
      ``not_sent`` (unlock retry, same key) or ``delivered``
      (ledger catches up, no resend).
    - ``deliver(..., idempotent_receiver=True)`` declares the
      receiver dedups by idempotency key end-to-end; only then may
      an unknown attempt be retried automatically, with the same
      key and only for the identical logical delivery.
* Pre-Rev2 ledgers (no attempts table / idempotency_key column)
  are migrated in place on first write; deliveries that were
  outcome-unknown before the upgrade left no attempt row and
  cannot be detected retroactively.
* Concurrency contract: ``deliver``, ``mark_delivered``,
  ``reconcile``, ``pending_delivery`` and
  ``discard_untrusted_history`` all serialise on the same exclusive
  lock (thread lock per instance plus flock on ``<ledger>.lock``
  for file ledgers), so separate instances/processes cannot race
  a send against a direct ``mark_delivered``. ``mark_delivered``
  is a caller assertion of confirmed delivery: it resolves a
  pending unknown attempt for the same fingerprint and refuses
  (``DeliveryUnknownError``) while a non-matching unknown attempt
  is pending. Do not call these methods on a *different* instance
  from inside ``send_fn`` -- it would wait on the lock ``deliver``
  already holds.
* Credentials: credential-shaped field names (aligned with
  ``channel/validate_pointer.py`` FORBIDDEN_KEYS, plus common
  variants) and credential-shaped values are *rejected* with
  :class:`CredentialRejectedError` before any fingerprint, payload,
  prompt, log line or ledger row is produced. The error names the
  field path only, never the value. Logs carry task/agent/action/
  reason and a fingerprint prefix only -- never content.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import re
import sqlite3
import threading
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional
from urllib.parse import quote as _url_quote

log = logging.getLogger("amos.orchestration.context_fingerprint")

SCHEMA_VERSION = 2
_DOMAIN = "amos-context-fingerprint/v1\n"
SECTIONS = ("shared_context", "role", "skills", "task_summary", "version")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,255}$")

# Aligned with channel/validate_pointer.py FORBIDDEN_KEYS, extended
# with common variants. Keys are compared after lower-casing and
# folding '-'/' ' to '_'.
_FORBIDDEN_KEYS = {
    "token", "password", "passwd", "secret", "api_key", "apikey",
    "cookie", "authorization", "credential", "credentials",
    "private_key", "access_token", "refresh_token", "session",
    "client_secret", "auth_token", "bearer", "ssh_key",
}
_FORBIDDEN_SUFFIXES = ("_token", "_secret", "_password", "_api_key",
                       "_private_key", "_credential", "_credentials")
_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{16,}"
    r"|Bearer\s+[A-Za-z0-9._-]{16,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


class CredentialRejectedError(ValueError):
    """Bundle carries a credential-shaped field/value; rejected whole."""


class LedgerCorruptError(RuntimeError):
    """Ledger exists but cannot be written/read as a valid ledger."""


class HistoryIndeterminateError(LedgerCorruptError):
    """Delivery history may exist but cannot be judged (fail-closed).

    Distinct from definitely-no-history, which plans a full send.
    ``reason`` is one of ``ledger_unreadable``,
    ``ledger_schema_missing``, ``record_malformed`` or
    ``record_hash_mismatch``. No automatic send is attempted.
    """

    def __init__(self, reason: str, task_id: str = "", agent_id: str = ""):
        super().__init__(
            f"delivery history indeterminate ({reason}) for "
            f"task={task_id} agent={agent_id}; refusing automatic "
            "resend until operator-confirmed discard")
        self.reason = reason
        self.task_id = task_id
        self.agent_id = agent_id


class DeliveryUnknownError(RuntimeError):
    """A send may have landed but the ledger cannot confirm it.

    Raised instead of retrying: automatic resend for this
    task+agent stays blocked until ``reconcile`` confirms
    ``not_sent`` or ``delivered`` for ``idempotency_key``.
    """

    def __init__(self, task_id: str, agent_id: str,
                 idempotency_key: Optional[str],
                 attempt_id: Optional[str] = None,
                 state: str = "delivery_unknown"):
        super().__init__(
            f"delivery outcome unknown for task={task_id} "
            f"agent={agent_id} state={state} "
            f"idempotency_key={idempotency_key}; automatic resend "
            "blocked until reconcile confirms not_sent/delivered")
        self.task_id = task_id
        self.agent_id = agent_id
        self.idempotency_key = idempotency_key
        self.attempt_id = attempt_id
        self.state = state


class SendNotDeliveredError(RuntimeError):
    """``send_fn`` declares the send definitely did not happen.

    This is the only send-failure signal that unlocks automatic
    retry; any other exception is treated as outcome-unknown.
    """


# --------------------------------------------------------------------------
# Normalisation + fingerprint
# --------------------------------------------------------------------------

def _is_forbidden_key(key: str) -> bool:
    norm = re.sub(r"[\s-]+", "_", key.strip().lower())
    return norm in _FORBIDDEN_KEYS or norm.endswith(_FORBIDDEN_SUFFIXES)


def _scan_credentials(obj: Any, path: str) -> None:
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ValueError(f"non-string key at {path}")
            if _is_forbidden_key(k):
                raise CredentialRejectedError(
                    f"credential-shaped field rejected at {path}.{k}")
            _scan_credentials(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _scan_credentials(v, f"{path}[{i}]")
    elif isinstance(obj, str) and _SECRET_VALUE_RE.search(obj):
        raise CredentialRejectedError(
            f"credential-shaped value rejected at {path}")


def _norm_str(s: str) -> str:
    s = unicodedata.normalize("NFC", s).replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in s.split("\n")).strip()


def _normalize(obj: Any) -> Any:
    if isinstance(obj, str):
        return _norm_str(obj)
    if isinstance(obj, Mapping):
        return {str(k): _normalize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_normalize(v) for v in obj]
    if isinstance(obj, bool) or obj is None or isinstance(obj, (int, float)):
        return obj
    raise ValueError(f"unsupported value type in bundle: {type(obj).__name__}")


def normalize_bundle(bundle: Mapping[str, Any]) -> dict:
    """Validate + normalise a context bundle. Raises on bad shape or
    credential-shaped content; never echoes credential values."""
    if not isinstance(bundle, Mapping):
        raise ValueError("bundle must be a mapping")
    _scan_credentials(bundle, "$")
    unknown = set(bundle) - set(SECTIONS)
    if unknown:
        raise ValueError(f"unknown bundle section(s): {sorted(unknown)}")
    missing = [s for s in SECTIONS if s not in bundle]
    if missing:
        raise ValueError(f"missing bundle section(s): {missing}")
    out = {s: _normalize(bundle[s]) for s in SECTIONS}
    skills = out["skills"]
    if not isinstance(skills, list) or not all(
            isinstance(x, str) for x in skills):
        raise ValueError("skills must be a list of strings")
    out["skills"] = sorted({x for x in skills if x})
    version = out["version"]
    if not isinstance(version, dict) or "context_revision" not in version:
        raise ValueError("version must be a mapping carrying context_revision")
    rev = version["context_revision"]
    if isinstance(rev, bool) or not isinstance(rev, (int, str)) or (
            isinstance(rev, str) and not rev):
        raise ValueError("version.context_revision must be a non-empty int/str")
    return out


def canonical_json(normalized: Mapping[str, Any]) -> str:
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint_of_normalized(normalized: Mapping[str, Any]) -> str:
    return _sha256_text(_DOMAIN + canonical_json(normalized))


def fingerprint(bundle: Mapping[str, Any]) -> str:
    """Stable sha256 fingerprint of a (raw) context bundle."""
    return fingerprint_of_normalized(normalize_bundle(bundle))


def section_hashes(normalized: Mapping[str, Any]) -> dict:
    return {s: _sha256_text(_DOMAIN + s + "\n" + canonical_json(
        {s: normalized[s]})) for s in SECTIONS}


# --------------------------------------------------------------------------
# Decision
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Decision:
    action: str                      # "reference" | "incremental" | "full"
    task_id: str
    agent_id: str
    context_revision: Any
    fingerprint: str
    reason: str
    previous_fingerprint: Optional[str] = None
    changed_sections: tuple = ()
    # Payload to send: None for reference; changed sections only for
    # incremental; the full normalised bundle for full.
    payload: Optional[dict] = field(default=None)
    # Stable idempotency key for this logical delivery (receiver-side
    # dedup); attempt_id/attempt_no identify the persisted attempt
    # row created by deliver() before send_fn runs (0/None in plan).
    idempotency_key: Optional[str] = None
    attempt_id: Optional[str] = None
    attempt_no: int = 0

    @property
    def reference(self) -> str:
        return (f"ctx:{self.task_id}/{self.agent_id}"
                f"@{self.context_revision}#{self.fingerprint[:16]}")


def render_prompt(decision: Decision) -> str:
    """Render the text a caller would inject for this decision.

    Reference decisions render a one-line pointer (no context body);
    incremental/full render the payload as canonical JSON. The
    idempotency key is included so a receiver that dedups by key
    can recognise a retry of the same logical delivery. Content
    here has already passed the credential scan.
    """
    key_part = (f"; idempotency_key={decision.idempotency_key}"
                if decision.idempotency_key else "")
    if decision.action == "reference":
        return (f"[context already delivered: {decision.reference}; "
                f"fingerprint={decision.fingerprint}{key_part}]")
    header = (f"[context {decision.action}: {decision.reference}; "
              f"fingerprint={decision.fingerprint}"
              + (f"; previous={decision.previous_fingerprint}"
                 if decision.previous_fingerprint else "")
              + (f"; changed={','.join(decision.changed_sections)}"
                 if decision.changed_sections else "")
              + key_part + "]")
    return header + "\n" + canonical_json(decision.payload or {})


# --------------------------------------------------------------------------
# Ledger + deduper
# --------------------------------------------------------------------------

_PENDING_STATES = ("intent", "delivery_unknown")


def _record_checksum(task_id: str, agent_id: str, revision: Any,
                     fp: str, section_hashes_json: str) -> str:
    return _sha256_text(_DOMAIN + "record\n" + canonical_json({
        "task_id": task_id, "agent_id": agent_id,
        "context_revision": revision, "fingerprint": fp,
        "section_hashes": section_hashes_json}))


def _derive_idempotency_key(task_id: str, agent_id: str, fp: str,
                            previous_fingerprint: Optional[str],
                            previous_key: Optional[str],
                            action: str) -> str:
    """Stable key for one logical delivery.

    Retries of the same delivery (same base record) reuse the key;
    chaining on the previous delivery's key makes a later
    re-delivery of identical content after intervening deliveries
    a distinct logical delivery with a fresh key.
    """
    return _sha256_text(_DOMAIN + "idempotency\n" + canonical_json({
        "task_id": task_id, "agent_id": agent_id, "fingerprint": fp,
        "previous_fingerprint": previous_fingerprint,
        "previous_idempotency_key": previous_key or "legacy",
        "action": action}))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class ContextDeduper:
    """Fingerprint ledger + send decisions for one ledger file.

    ``ledger_path`` may be ``":memory:"`` (single instance only) or a
    filesystem path (created if absent; parent dir must exist).
    See the module docstring for the delivery_unknown /
    indeterminate-history / concurrency contracts.
    """

    def __init__(self, ledger_path: str | Path):
        self.ledger_path = str(ledger_path)
        self._thread_lock = threading.RLock()
        self._lock_owner: Optional[int] = None
        self._lock_depth = 0
        self._memory_conn: Optional[sqlite3.Connection] = None
        if self.ledger_path == ":memory:":
            self._memory_conn = self._connect()
            self._init_schema(self._memory_conn)

    # -- plumbing ------------------------------------------------------
    def _connect(self, read_only: bool = False) -> sqlite3.Connection:
        if read_only and self.ledger_path != ":memory:":
            uri = "file:" + _url_quote(self.ledger_path) + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=30.0,
                                   isolation_level=None,
                                   check_same_thread=False)
        else:
            conn = sqlite3.connect(self.ledger_path, timeout=30.0,
                                   isolation_level=None,
                                   check_same_thread=False)
            # Intent rows must survive a crash before send_fn runs.
            conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @staticmethod
    def _init_schema(conn: sqlite3.Connection) -> None:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS context_deliveries ("
            " task_id TEXT NOT NULL,"
            " agent_id TEXT NOT NULL,"
            " context_revision TEXT NOT NULL,"
            " fingerprint TEXT NOT NULL,"
            " section_hashes_json TEXT NOT NULL,"
            " record_checksum TEXT NOT NULL,"
            " delivered_at TEXT NOT NULL,"
            " idempotency_key TEXT,"
            " PRIMARY KEY (task_id, agent_id, context_revision))")
        cols = {row[1] for row in conn.execute(
            "PRAGMA table_info(context_deliveries)")}
        if "idempotency_key" not in cols:  # pre-Rev2 ledger migration
            conn.execute("ALTER TABLE context_deliveries"
                         " ADD COLUMN idempotency_key TEXT")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS context_delivery_attempts ("
            " attempt_id TEXT PRIMARY KEY,"
            " idempotency_key TEXT NOT NULL,"
            " attempt_no INTEGER NOT NULL,"
            " task_id TEXT NOT NULL,"
            " agent_id TEXT NOT NULL,"
            " context_revision TEXT NOT NULL,"
            " fingerprint TEXT NOT NULL,"
            " section_hashes_json TEXT NOT NULL,"
            " action TEXT NOT NULL,"
            " previous_fingerprint TEXT,"
            " state TEXT NOT NULL,"
            " detail TEXT,"
            " created_at TEXT NOT NULL,"
            " updated_at TEXT NOT NULL)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ctxfp_attempts_task"
            " ON context_delivery_attempts (task_id, agent_id, state)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ctxfp_attempts_key"
            " ON context_delivery_attempts (idempotency_key)")

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        """Serialise all ledger operations across threads/processes.

        Reentrant for the holding thread of this instance (deliver
        calls mark/plan helpers under the same lock); flock on
        ``<ledger>.lock`` serialises separate instances/processes.
        """
        with self._thread_lock:
            ident = threading.get_ident()
            if self._lock_owner == ident and self._lock_depth > 0:
                self._lock_depth += 1
                try:
                    yield
                finally:
                    self._lock_depth -= 1
                return
            if self.ledger_path == ":memory:":
                self._lock_owner, self._lock_depth = ident, 1
                try:
                    yield
                finally:
                    self._lock_owner, self._lock_depth = None, 0
                return
            lock_path = self.ledger_path + ".lock"
            with open(lock_path, "a+") as fh:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                self._lock_owner, self._lock_depth = ident, 1
                try:
                    yield
                finally:
                    self._lock_owner, self._lock_depth = None, 0
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _check_id(name: str, value: Any) -> str:
        if not isinstance(value, str) or not _ID_RE.match(value):
            raise ValueError(f"{name} must be a simple identifier string")
        if _SECRET_VALUE_RE.search(value):
            raise CredentialRejectedError(f"credential-shaped {name} rejected")
        return value

    def _read_state(self, task_id: str, agent_id: str) -> dict:
        """Return {"prev": record|None, "pending": attempt|None}.

        Raises HistoryIndeterminateError when history may exist but
        cannot be judged; prev=None only when there is definitely
        no delivered history for this task+agent.
        """
        def indeterminate(reason: str):
            return HistoryIndeterminateError(reason, task_id, agent_id)

        if self._memory_conn is not None:
            conn, close = self._memory_conn, False
        elif not Path(self.ledger_path).exists():
            return {"prev": None, "pending": None}
        else:
            try:
                conn, close = self._connect(read_only=True), True
            except sqlite3.Error:
                raise indeterminate("ledger_unreadable")
        try:
            try:
                tables = {row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                    " AND name NOT LIKE 'sqlite_%'")}
            except sqlite3.Error:
                raise indeterminate("ledger_unreadable")
            # Rev3/Rev4 (P1-A-R2-1): the ledger path exists (absent
            # path returned above), so its schema must be positively
            # identified as a supported version before any planning
            # or sending. Zero-byte/truncated files, empty SQLite,
            # foreign/extra tables, partial initialisation and any
            # column/type/NOT NULL/PK deviation are indeterminate --
            # history may have existed and been lost -- never
            # definite no-history. Supported shapes, exactly:
            #   legacy:  7-col deliveries, no attempts table
            #   current: 8-col deliveries + 14-col attempts
            # Column order is part of the signature (positional
            # INSERTs depend on it). The only unlock for an
            # unidentified schema is operator-confirmed
            # discard_untrusted_history.
            def signature(table):
                # table_xinfo, not table_info: the latter hides
                # generated/hidden columns, which still change
                # positional-INSERT column counts (Rev5, r4).
                # r[6] is the hidden flag: 0 ordinary, 2/3 generated.
                return tuple(
                    (r[1], (r[2] or "").upper(), r[3], r[5], r[6])
                    for r in conn.execute(
                        f"PRAGMA table_xinfo({table})"))

            def cols(*spec):
                # spec: (name, type, notnull, pk) per ordinary
                # column; hidden flag must be 0 for every column.
                return tuple(c + (0,) for c in spec)

            legacy_deliveries = cols(
                ("task_id", "TEXT", 1, 1), ("agent_id", "TEXT", 1, 2),
                ("context_revision", "TEXT", 1, 3),
                ("fingerprint", "TEXT", 1, 0),
                ("section_hashes_json", "TEXT", 1, 0),
                ("record_checksum", "TEXT", 1, 0),
                ("delivered_at", "TEXT", 1, 0))
            current_deliveries = legacy_deliveries + cols(
                ("idempotency_key", "TEXT", 0, 0))
            current_attempts = cols(
                ("attempt_id", "TEXT", 0, 1),
                ("idempotency_key", "TEXT", 1, 0),
                ("attempt_no", "INTEGER", 1, 0),
                ("task_id", "TEXT", 1, 0), ("agent_id", "TEXT", 1, 0),
                ("context_revision", "TEXT", 1, 0),
                ("fingerprint", "TEXT", 1, 0),
                ("section_hashes_json", "TEXT", 1, 0),
                ("action", "TEXT", 1, 0),
                ("previous_fingerprint", "TEXT", 0, 0),
                ("state", "TEXT", 1, 0), ("detail", "TEXT", 0, 0),
                ("created_at", "TEXT", 1, 0),
                ("updated_at", "TEXT", 1, 0))
            try:
                if tables == {"context_deliveries"}:
                    if signature("context_deliveries") \
                            != legacy_deliveries:
                        raise indeterminate("ledger_schema_missing")
                    has_attempts = False
                elif tables == {"context_deliveries",
                                "context_delivery_attempts"}:
                    if signature("context_deliveries") \
                            != current_deliveries or signature(
                                "context_delivery_attempts") \
                            != current_attempts:
                        raise indeterminate("ledger_schema_missing")
                    has_attempts = True
                else:
                    raise indeterminate("ledger_schema_missing")
                # Other schema objects can change write semantics
                # (Rev5, r4): only the two known attempts indexes
                # and PK autoindexes may exist; no triggers, views,
                # extra/unique indexes. Table DDL must not carry
                # CHECK/DEFAULT/COLLATE/REFERENCES/GENERATED or
                # WITHOUT ROWID/STRICT -- none are in a supported
                # schema.
                known_indexes = {
                    "idx_ctxfp_attempts_task":
                        ("context_delivery_attempts",
                         ("task_id", "agent_id", "state")),
                    "idx_ctxfp_attempts_key":
                        ("context_delivery_attempts",
                         ("idempotency_key",)),
                }
                for obj_type, name, tbl, sql in conn.execute(
                        "SELECT type, name, tbl_name, sql"
                        " FROM sqlite_master"
                        " WHERE name NOT LIKE 'sqlite_%'"):
                    if obj_type == "table":
                        if re.search(
                                r"\b(CHECK|DEFAULT|COLLATE|REFERENCES|UNIQUE"
                                r"|GENERATED|STRICT)\b"
                                r"|WITHOUT\s+ROWID",
                                (sql or "").upper()):
                            raise indeterminate(
                                "ledger_schema_missing")
                    elif obj_type == "index" \
                            and name in known_indexes:
                        want_tbl, want_cols = known_indexes[name]
                        info = [r for r in conn.execute(
                            f"PRAGMA index_list({tbl})")
                            if r[1] == name]
                        got_cols = tuple(
                            r[2] for r in conn.execute(
                                f"PRAGMA index_info({name})"))
                        if tbl != want_tbl or len(info) != 1 \
                                or info[0][2] != 0 \
                                or got_cols != want_cols:
                            raise indeterminate(
                                "ledger_schema_missing")
                    else:
                        raise indeterminate("ledger_schema_missing")
                for tbl in tables:
                    if conn.execute(
                            f"PRAGMA foreign_key_list({tbl})"
                    ).fetchone() is not None:
                        raise indeterminate("ledger_schema_missing")
                # Exact index set per table, enumerated via
                # index_list so sqlite_autoindex_* entries (PK and
                # table/column UNIQUE constraints) are included
                # (Rev6, r5). Each entry: (name-or-None-for-PK-
                # autoindex, unique, origin, partial, key columns
                # with (name, desc, collation) via index_xinfo).
                def index_signature(tbl):
                    sig = []
                    for r in conn.execute(
                            f"PRAGMA index_list({tbl})"):
                        # seq, name, unique, origin, partial
                        name = None if r[3] == "pk" else r[1]
                        keys = tuple(
                            (x[2], x[3], x[4])
                            for x in conn.execute(
                                f"PRAGMA index_xinfo({r[1]})")
                            if x[5])
                        sig.append((name, r[2], r[3], r[4], keys))
                    return sorted(sig, key=lambda s: s[0] or "")

                def idx(name, unique, origin, *cols):
                    return (name, unique, origin, 0, tuple(
                        (c, 0, "BINARY") for c in cols))

                expected_indexes = {
                    "context_deliveries": [idx(
                        None, 1, "pk", "task_id", "agent_id",
                        "context_revision")],
                    "context_delivery_attempts": sorted([
                        idx(None, 1, "pk", "attempt_id"),
                        idx("idx_ctxfp_attempts_task", 0, "c",
                            "task_id", "agent_id", "state"),
                        idx("idx_ctxfp_attempts_key", 0, "c",
                            "idempotency_key"),
                    ], key=lambda s: s[0] or ""),
                }
                for tbl in tables:
                    if index_signature(tbl) \
                            != expected_indexes[tbl]:
                        raise indeterminate("ledger_schema_missing")
            except sqlite3.Error:
                raise indeterminate("ledger_unreadable")
            has_deliveries = True
            prev = None
            pending = None
            try:
                if has_attempts:
                    row = conn.execute(
                        "SELECT attempt_id, idempotency_key, attempt_no,"
                        " context_revision, fingerprint,"
                        " section_hashes_json, action, state"
                        " FROM context_delivery_attempts"
                        " WHERE task_id=? AND agent_id=?"
                        " AND state IN ('intent', 'delivery_unknown')"
                        " ORDER BY rowid DESC LIMIT 1",
                        (task_id, agent_id)).fetchone()
                    if row is not None:
                        pending = self._validate_attempt(row, indeterminate)
                if has_deliveries:
                    cols = {r[1] for r in conn.execute(
                        "PRAGMA table_info(context_deliveries)")}
                    required = {"task_id", "agent_id", "context_revision",
                                "fingerprint", "section_hashes_json",
                                "record_checksum"}
                    if not required.issubset(cols):
                        raise indeterminate("ledger_schema_missing")
                    key_col = ("idempotency_key"
                               if "idempotency_key" in cols else "NULL")
                    row = conn.execute(
                        "SELECT context_revision, fingerprint,"
                        " section_hashes_json, record_checksum, "
                        + key_col +
                        " FROM context_deliveries"
                        " WHERE task_id=? AND agent_id=?"
                        " ORDER BY rowid DESC LIMIT 1",
                        (task_id, agent_id)).fetchone()
                    if row is not None:
                        prev = self._validate_record(
                            task_id, agent_id, row, indeterminate)
            except sqlite3.Error:
                raise indeterminate("ledger_unreadable")
            return {"prev": prev, "pending": pending}
        finally:
            if close:
                conn.close()

    @staticmethod
    def _validate_record(task_id, agent_id, row, indeterminate) -> dict:
        revision_json, fp, hashes_json, checksum, key = row
        try:
            revision = json.loads(revision_json)
            hashes = json.loads(hashes_json)
        except (ValueError, TypeError):
            raise indeterminate("record_malformed")
        if (not isinstance(fp, str) or not _HEX64_RE.match(fp)
                or not isinstance(hashes, dict)
                or set(hashes) != set(SECTIONS)
                or not all(isinstance(v, str) and _HEX64_RE.match(v)
                           for v in hashes.values())
                or (key is not None and not (
                    isinstance(key, str) and _HEX64_RE.match(key)))):
            raise indeterminate("record_malformed")
        if checksum != _record_checksum(task_id, agent_id, revision,
                                         fp, hashes_json):
            raise indeterminate("record_hash_mismatch")
        return {"context_revision": revision, "fingerprint": fp,
                "section_hashes": hashes, "idempotency_key": key}

    @staticmethod
    def _validate_attempt(row, indeterminate) -> dict:
        (attempt_id, key, attempt_no, revision_json, fp,
         hashes_json, action, state) = row
        try:
            revision = json.loads(revision_json)
            hashes = json.loads(hashes_json)
        except (ValueError, TypeError):
            raise indeterminate("record_malformed")
        if (not isinstance(fp, str) or not _HEX64_RE.match(fp)
                or not isinstance(key, str) or not _HEX64_RE.match(key)
                or not isinstance(hashes, dict)
                or set(hashes) != set(SECTIONS)
                or action not in ("full", "incremental")
                or state not in _PENDING_STATES):
            raise indeterminate("record_malformed")
        return {"attempt_id": attempt_id, "idempotency_key": key,
                "attempt_no": attempt_no, "context_revision": revision,
                "fingerprint": fp, "section_hashes_json": hashes_json,
                "action": action, "state": state}

    def _plan_from_state(self, task_id, agent_id, normalized, state):
        fp = fingerprint_of_normalized(normalized)
        revision = normalized["version"]["context_revision"]
        prev = state["prev"]
        if prev is None:
            decision = Decision(
                "full", task_id, agent_id, revision, fp,
                reason="no_history", payload=normalized,
                changed_sections=SECTIONS,
                idempotency_key=_derive_idempotency_key(
                    task_id, agent_id, fp, None, None, "full"))
        elif prev["fingerprint"] == fp:
            decision = Decision(
                "reference", task_id, agent_id, revision, fp,
                reason="unchanged", previous_fingerprint=fp,
                idempotency_key=prev["idempotency_key"])
        else:
            hashes = section_hashes(normalized)
            changed = tuple(s for s in SECTIONS
                            if hashes[s] != prev["section_hashes"][s])
            if not changed:
                # Fingerprint differs but every section hash matches:
                # stored state is inconsistent, history unjudgeable.
                raise HistoryIndeterminateError(
                    "record_hash_mismatch", task_id, agent_id)
            decision = Decision(
                "incremental", task_id, agent_id, revision, fp,
                reason="changed",
                previous_fingerprint=prev["fingerprint"],
                changed_sections=changed,
                payload={s: normalized[s] for s in changed},
                idempotency_key=_derive_idempotency_key(
                    task_id, agent_id, fp, prev["fingerprint"],
                    prev["idempotency_key"], "incremental"))
        log.info("ctxfp plan task=%s agent=%s action=%s reason=%s fp=%s",
                 task_id, agent_id, decision.action, decision.reason,
                 fp[:16])
        return decision

    @staticmethod
    def _unknown_error(task_id, agent_id, pending):
        return DeliveryUnknownError(
            task_id, agent_id, pending["idempotency_key"],
            pending["attempt_id"], pending["state"])

    # -- attempt persistence -------------------------------------------
    def _write_conn(self):
        if self._memory_conn is not None:
            return self._memory_conn, False
        return self._connect(), True

    def _begin_attempt(self, decision: Decision, normalized: dict):
        """Persist the intent row BEFORE send_fn runs.

        Raises LedgerCorruptError (send must not be attempted) or
        DeliveryUnknownError (a different pending attempt appeared).
        """
        hashes_json = canonical_json(section_hashes(normalized))
        attempt_id = uuid.uuid4().hex
        now = _now()
        try:
            conn, close = self._write_conn()
            try:
                self._init_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT attempt_id, idempotency_key, state"
                        " FROM context_delivery_attempts"
                        " WHERE task_id=? AND agent_id=?"
                        " AND state IN ('intent', 'delivery_unknown')"
                        " AND idempotency_key != ? LIMIT 1",
                        (decision.task_id, decision.agent_id,
                         decision.idempotency_key)).fetchone()
                    if row is not None:
                        conn.execute("ROLLBACK")
                        raise DeliveryUnknownError(
                            decision.task_id, decision.agent_id,
                            row[1], row[0], row[2])
                    attempt_no = conn.execute(
                        "SELECT COALESCE(MAX(attempt_no), 0) + 1"
                        " FROM context_delivery_attempts"
                        " WHERE idempotency_key=?",
                        (decision.idempotency_key,)).fetchone()[0]
                    conn.execute(
                        "INSERT INTO context_delivery_attempts VALUES"
                        " (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (attempt_id, decision.idempotency_key, attempt_no,
                         decision.task_id, decision.agent_id,
                         canonical_json(decision.context_revision),
                         decision.fingerprint, hashes_json,
                         decision.action, decision.previous_fingerprint,
                         "intent", None, now, now))
                    conn.execute("COMMIT")
                except BaseException:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise
            finally:
                if close:
                    conn.close()
        except DeliveryUnknownError:
            raise
        except sqlite3.Error as exc:
            raise LedgerCorruptError(
                "cannot persist delivery intent; send not attempted"
            ) from exc
        log.info("ctxfp intent task=%s agent=%s attempt=%s key=%s",
                 decision.task_id, decision.agent_id, attempt_no,
                 (decision.idempotency_key or "")[:16])
        return Decision(
            decision.action, decision.task_id, decision.agent_id,
            decision.context_revision, decision.fingerprint,
            decision.reason,
            previous_fingerprint=decision.previous_fingerprint,
            changed_sections=decision.changed_sections,
            payload=decision.payload,
            idempotency_key=decision.idempotency_key,
            attempt_id=attempt_id, attempt_no=attempt_no)

    def _set_attempt_state(self, attempt_id: str, state: str,
                           detail: Optional[str] = None) -> None:
        """Update one attempt row. Raises sqlite3.Error on failure."""
        conn, close = self._write_conn()
        try:
            self._init_schema(conn)
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "UPDATE context_delivery_attempts"
                    " SET state=?, detail=?, updated_at=?"
                    " WHERE attempt_id=?",
                    (state, detail, _now(), attempt_id))
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        finally:
            if close:
                conn.close()

    def _resolve_attempts(self, task_id, agent_id, key, state,
                          detail=None):
        """Move every pending attempt for one key to a final state."""
        conn, close = self._write_conn()
        try:
            self._init_schema(conn)
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "UPDATE context_delivery_attempts"
                    " SET state=?, detail=?, updated_at=?"
                    " WHERE task_id=? AND agent_id=?"
                    " AND idempotency_key=?"
                    " AND state IN ('intent', 'delivery_unknown')",
                    (state, detail, _now(), task_id, agent_id, key))
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        finally:
            if close:
                conn.close()

    def _commit_delivered(self, task_id, agent_id, revision, fp,
                          hashes_json, idempotency_key):
        """Atomically record delivery + resolve pending attempts.

        One transaction: the delivered record and the attempt-state
        transition land together or not at all. Raises sqlite3.Error
        on failure (caller decides unknown vs corrupt semantics).
        """
        checksum = _record_checksum(task_id, agent_id, revision, fp,
                                     hashes_json)
        now = _now()
        conn, close = self._write_conn()
        try:
            self._init_schema(conn)
            conn.execute("BEGIN IMMEDIATE")
            try:
                # One row per (task, agent, context_revision); a
                # re-delivery of the same triple replaces that row
                # (fresh rowid, so "latest" ordering stays correct
                # even if revisions move backwards). Rows for other
                # revisions are retained as history.
                conn.execute(
                    "DELETE FROM context_deliveries WHERE task_id=?"
                    " AND agent_id=? AND context_revision=?",
                    (task_id, agent_id, canonical_json(revision)))
                conn.execute(
                    "INSERT INTO context_deliveries VALUES"
                    " (?,?,?,?,?,?,?,?)",
                    (task_id, agent_id, canonical_json(revision), fp,
                     hashes_json, checksum, now, idempotency_key))
                if idempotency_key is not None:
                    conn.execute(
                        "UPDATE context_delivery_attempts"
                        " SET state='delivered', updated_at=?"
                        " WHERE task_id=? AND agent_id=?"
                        " AND idempotency_key=?"
                        " AND state IN ('intent', 'delivery_unknown')",
                        (now, task_id, agent_id, idempotency_key))
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        finally:
            if close:
                conn.close()
        log.info("ctxfp recorded task=%s agent=%s fp=%s",
                 task_id, agent_id, fp[:16])

    # -- public API ----------------------------------------------------
    def plan(self, task_id: str, agent_id: str,
             bundle: Mapping[str, Any]) -> Decision:
        """Decide reference/incremental/full without sending.

        Raises DeliveryUnknownError while an unknown attempt is
        pending and HistoryIndeterminateError when history cannot
        be judged; both fail closed (no automatic resend).
        """
        task_id = self._check_id("task_id", task_id)
        agent_id = self._check_id("agent_id", agent_id)
        normalized = normalize_bundle(bundle)
        with self._exclusive():
            state = self._read_state(task_id, agent_id)
            if state["pending"] is not None:
                raise self._unknown_error(task_id, agent_id,
                                          state["pending"])
            return self._plan_from_state(task_id, agent_id, normalized,
                                         state)

    def pending_delivery(self, task_id: str, agent_id: str):
        """Return the pending unknown attempt dict, or None."""
        task_id = self._check_id("task_id", task_id)
        agent_id = self._check_id("agent_id", agent_id)
        with self._exclusive():
            state = self._read_state(task_id, agent_id)
        pending = state["pending"]
        if pending is None:
            return None
        return {k: pending[k] for k in
                ("attempt_id", "idempotency_key", "attempt_no",
                 "fingerprint", "action", "state")}

    def reconcile(self, task_id: str, agent_id: str,
                  idempotency_key: str, outcome: str) -> None:
        """Resolve a pending unknown attempt by external confirmation.

        ``outcome="not_sent"`` unlocks automatic retry (same stable
        key, new attempt); ``outcome="delivered"`` records the
        delivery from the persisted attempt without resending.
        """
        task_id = self._check_id("task_id", task_id)
        agent_id = self._check_id("agent_id", agent_id)
        if outcome not in ("delivered", "not_sent"):
            raise ValueError("outcome must be 'delivered' or 'not_sent'")
        with self._exclusive():
            state = self._read_state(task_id, agent_id)
            pending = state["pending"]
            if pending is None:
                raise ValueError("no pending delivery to reconcile")
            if pending["idempotency_key"] != idempotency_key:
                raise ValueError(
                    "idempotency_key does not match pending delivery")
            try:
                if outcome == "delivered":
                    self._commit_delivered(
                        task_id, agent_id,
                        pending["context_revision"],
                        pending["fingerprint"],
                        pending["section_hashes_json"],
                        pending["idempotency_key"])
                else:
                    self._resolve_attempts(
                        task_id, agent_id, idempotency_key, "not_sent",
                        detail="reconciled_not_sent")
            except sqlite3.Error as exc:
                raise LedgerCorruptError(
                    "ledger is not writable as a valid SQLite ledger"
                ) from exc
        log.info("ctxfp reconciled task=%s agent=%s outcome=%s key=%s",
                 task_id, agent_id, outcome, idempotency_key[:16])

    def discard_untrusted_history(self, task_id: str, agent_id: str,
                                  operator_confirmed: bool = False) -> None:
        """Drop this task+agent's ledger rows (operator override).

        Only for indeterminate history, after external confirmation
        that a full resend is safe; requires the explicit
        ``operator_confirmed=True``. Afterwards the next plan is a
        definite-no-history full send. A wholly corrupt ledger file
        cannot be repaired this way -- move it aside manually.
        """
        task_id = self._check_id("task_id", task_id)
        agent_id = self._check_id("agent_id", agent_id)
        if operator_confirmed is not True:
            raise ValueError(
                "discard_untrusted_history requires "
                "operator_confirmed=True after external confirmation")
        with self._exclusive():
            try:
                conn, close = self._write_conn()
                try:
                    self._init_schema(conn)
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        conn.execute(
                            "DELETE FROM context_deliveries"
                            " WHERE task_id=? AND agent_id=?",
                            (task_id, agent_id))
                        conn.execute(
                            "DELETE FROM context_delivery_attempts"
                            " WHERE task_id=? AND agent_id=?",
                            (task_id, agent_id))
                        conn.execute("COMMIT")
                    except BaseException:
                        try:
                            conn.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                        raise
                finally:
                    if close:
                        conn.close()
            except sqlite3.Error as exc:
                raise LedgerCorruptError(
                    "ledger is not writable as a valid SQLite ledger"
                ) from exc
        log.info("ctxfp discarded history task=%s agent=%s",
                 task_id, agent_id)

    def mark_delivered(self, task_id: str, agent_id: str,
                       bundle: Mapping[str, Any],
                       expected_fingerprint: Optional[str] = None) -> str:
        """Record a confirmed delivery. Returns the fingerprint.

        Concurrency contract: serialises on the same exclusive
        thread+file lock as ``deliver``/``reconcile``, so direct
        calls from separate instances/processes cannot race a send.
        This is a caller assertion that delivery definitely landed:
        it resolves a pending unknown attempt for the same
        fingerprint, and refuses with DeliveryUnknownError while a
        non-matching unknown attempt is pending. Indeterminate
        history raises HistoryIndeterminateError.
        """
        task_id = self._check_id("task_id", task_id)
        agent_id = self._check_id("agent_id", agent_id)
        normalized = normalize_bundle(bundle)
        fp = fingerprint_of_normalized(normalized)
        if expected_fingerprint is not None and expected_fingerprint != fp:
            raise ValueError("fingerprint mismatch: bundle changed since plan")
        revision = normalized["version"]["context_revision"]
        hashes_json = canonical_json(section_hashes(normalized))
        with self._exclusive():
            state = self._read_state(task_id, agent_id)
            pending = state["pending"]
            if pending is not None and pending["fingerprint"] != fp:
                raise self._unknown_error(task_id, agent_id, pending)
            if pending is not None:
                key = pending["idempotency_key"]
            elif state["prev"] is not None and \
                    state["prev"]["fingerprint"] == fp:
                key = state["prev"]["idempotency_key"]
            else:
                prev = state["prev"]
                key = _derive_idempotency_key(
                    task_id, agent_id, fp,
                    prev["fingerprint"] if prev else None,
                    prev["idempotency_key"] if prev else None,
                    "incremental" if prev else "full")
            try:
                self._commit_delivered(task_id, agent_id, revision, fp,
                                       hashes_json, key)
            except sqlite3.Error as exc:
                raise LedgerCorruptError(
                    "ledger is not writable as a valid SQLite ledger"
                ) from exc
        return fp

    def deliver(self, task_id: str, agent_id: str,
                bundle: Mapping[str, Any],
                send_fn: Callable[[Decision], Any],
                idempotent_receiver: bool = False) -> Decision:
        """Plan, persist intent, send, then record -- serialised
        w.r.t. other deliveries on the same ledger.

        ``send_fn(decision)`` performs the actual (mock) injection
        of ``render_prompt(decision)`` / ``decision.payload``; it is
        not called for a reference decision, nor when the intent
        row cannot be persisted, nor while a previous attempt is
        delivery_unknown (unless ``idempotent_receiver=True``
        declares receiver-side dedup by ``decision.idempotency_key``
        and this is the identical logical delivery). Raise
        :class:`SendNotDeliveredError` from ``send_fn`` only when
        non-delivery is definite; any other failure, or a ledger
        failure after ``send_fn`` returns, raises
        :class:`DeliveryUnknownError` and blocks automatic resend
        until :meth:`reconcile`.
        """
        # Validate/scan before taking the lock or touching the ledger.
        task_id = self._check_id("task_id", task_id)
        agent_id = self._check_id("agent_id", agent_id)
        normalized = normalize_bundle(bundle)
        with self._exclusive():
            state = self._read_state(task_id, agent_id)
            decision = self._plan_from_state(task_id, agent_id,
                                             normalized, state)
            pending = state["pending"]
            if pending is not None:
                resumable = (
                    idempotent_receiver
                    and decision.action != "reference"
                    and pending["idempotency_key"]
                    == decision.idempotency_key
                    and pending["fingerprint"] == decision.fingerprint)
                if not resumable:
                    raise self._unknown_error(task_id, agent_id, pending)
                log.info("ctxfp idempotent retry task=%s agent=%s "
                         "key=%s", task_id, agent_id,
                         pending["idempotency_key"][:16])
            if decision.action == "reference":
                return decision
            decision = self._begin_attempt(decision, normalized)
            try:
                send_fn(decision)
            except SendNotDeliveredError:
                try:
                    self._set_attempt_state(
                        decision.attempt_id, "not_sent",
                        detail="send_declared_not_delivered")
                except sqlite3.Error as exc:
                    # Definitely not sent, but the unlock could not
                    # be persisted: the leftover intent blocks until
                    # reconcile, which is the safe direction.
                    raise DeliveryUnknownError(
                        task_id, agent_id, decision.idempotency_key,
                        decision.attempt_id, "intent") from exc
                raise
            except BaseException as exc:
                try:
                    self._set_attempt_state(
                        decision.attempt_id, "delivery_unknown",
                        detail=type(exc).__name__)
                except sqlite3.Error:
                    pass  # leftover intent blocks identically
                if isinstance(exc, Exception):
                    raise DeliveryUnknownError(
                        task_id, agent_id, decision.idempotency_key,
                        decision.attempt_id) from exc
                raise
            try:
                self._commit_delivered(
                    task_id, agent_id, decision.context_revision,
                    decision.fingerprint,
                    canonical_json(section_hashes(normalized)),
                    decision.idempotency_key)
            except sqlite3.Error as exc:
                try:
                    self._set_attempt_state(
                        decision.attempt_id, "delivery_unknown",
                        detail="ledger_write_failed_after_send")
                except sqlite3.Error:
                    pass  # leftover intent blocks identically
                raise DeliveryUnknownError(
                    task_id, agent_id, decision.idempotency_key,
                    decision.attempt_id) from exc
            return decision
