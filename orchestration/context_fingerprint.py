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
    - ``full``        -- no history, corrupted/unreadable ledger,
      record checksum / hash mismatch, or malformed stored record:
      safe full snapshot. Never guess that the agent is in sync.
  Records are keyed by task + agent, so identical context is never
  reused across tasks or agents.
* ``deliver`` runs plan -> send -> record under an exclusive lock
  (flock on ``<ledger>.lock`` for file ledgers, so separate
  instances/processes serialise too). The record is written only
  after ``send_fn`` succeeds, so a failed send is retried in full /
  incrementally instead of being silently deduplicated. Concurrent
  deliveries for the same task+agent therefore send at most once
  for an unchanged bundle.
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
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional

log = logging.getLogger("amos.orchestration.context_fingerprint")

SCHEMA_VERSION = 1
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

    @property
    def reference(self) -> str:
        return (f"ctx:{self.task_id}/{self.agent_id}"
                f"@{self.context_revision}#{self.fingerprint[:16]}")


def render_prompt(decision: Decision) -> str:
    """Render the text a caller would inject for this decision.

    Reference decisions render a one-line pointer (no context body);
    incremental/full render the payload as canonical JSON. Content
    here has already passed the credential scan.
    """
    if decision.action == "reference":
        return (f"[context already delivered: {decision.reference}; "
                f"fingerprint={decision.fingerprint}]")
    header = (f"[context {decision.action}: {decision.reference}; "
              f"fingerprint={decision.fingerprint}"
              + (f"; previous={decision.previous_fingerprint}"
                 if decision.previous_fingerprint else "")
              + (f"; changed={','.join(decision.changed_sections)}"
                 if decision.changed_sections else "")
              + "]")
    return header + "\n" + canonical_json(decision.payload or {})


# --------------------------------------------------------------------------
# Ledger + deduper
# --------------------------------------------------------------------------

def _record_checksum(task_id: str, agent_id: str, revision: Any,
                     fp: str, section_hashes_json: str) -> str:
    return _sha256_text(_DOMAIN + "record\n" + canonical_json({
        "task_id": task_id, "agent_id": agent_id,
        "context_revision": revision, "fingerprint": fp,
        "section_hashes": section_hashes_json}))


class ContextDeduper:
    """Fingerprint ledger + send decisions for one ledger file.

    ``ledger_path`` may be ``":memory:"`` (single instance only) or a
    filesystem path (created if absent; parent dir must exist).
    """

    def __init__(self, ledger_path: str | Path):
        self.ledger_path = str(ledger_path)
        self._thread_lock = threading.RLock()
        self._memory_conn: Optional[sqlite3.Connection] = None
        if self.ledger_path == ":memory:":
            self._memory_conn = self._connect()
            self._init_schema(self._memory_conn)

    # -- plumbing ------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.ledger_path, timeout=30.0,
                               isolation_level=None,
                               check_same_thread=False)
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
            " PRIMARY KEY (task_id, agent_id, context_revision))")

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        """Serialise plan->send->record across threads and processes."""
        with self._thread_lock:
            if self.ledger_path == ":memory:":
                yield
                return
            lock_path = self.ledger_path + ".lock"
            with open(lock_path, "a+") as fh:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _check_id(name: str, value: Any) -> str:
        if not isinstance(value, str) or not _ID_RE.match(value):
            raise ValueError(f"{name} must be a simple identifier string")
        if _SECRET_VALUE_RE.search(value):
            raise CredentialRejectedError(f"credential-shaped {name} rejected")
        return value

    def _latest_record(self, task_id: str, agent_id: str):
        """Return (row_dict|None, problem|None).

        problem is a reason string when history exists but cannot be
        trusted (corrupt DB / malformed row / checksum mismatch);
        callers must then fall back to a full send.
        """
        try:
            if self._memory_conn is not None:
                conn, close = self._memory_conn, False
            else:
                conn, close = self._connect(), True
            try:
                self._init_schema(conn)
                row = conn.execute(
                    "SELECT context_revision, fingerprint,"
                    " section_hashes_json, record_checksum"
                    " FROM context_deliveries"
                    " WHERE task_id=? AND agent_id=?"
                    " ORDER BY rowid DESC LIMIT 1",
                    (task_id, agent_id)).fetchone()
            finally:
                if close:
                    conn.close()
        except sqlite3.Error:
            return None, "ledger_unreadable"
        if row is None:
            return None, None
        revision_json, fp, hashes_json, checksum = row
        try:
            revision = json.loads(revision_json)
            hashes = json.loads(hashes_json)
        except (ValueError, TypeError):
            return None, "record_malformed"
        if (not isinstance(fp, str) or not _HEX64_RE.match(fp)
                or not isinstance(hashes, dict)
                or set(hashes) != set(SECTIONS)
                or not all(isinstance(v, str) and _HEX64_RE.match(v)
                           for v in hashes.values())):
            return None, "record_malformed"
        if checksum != _record_checksum(task_id, agent_id, revision,
                                         fp, hashes_json):
            return None, "record_hash_mismatch"
        return {"context_revision": revision, "fingerprint": fp,
                "section_hashes": hashes}, None

    # -- public API ----------------------------------------------------
    def plan(self, task_id: str, agent_id: str,
             bundle: Mapping[str, Any]) -> Decision:
        task_id = self._check_id("task_id", task_id)
        agent_id = self._check_id("agent_id", agent_id)
        normalized = normalize_bundle(bundle)
        fp = fingerprint_of_normalized(normalized)
        revision = normalized["version"]["context_revision"]
        prev, problem = self._latest_record(task_id, agent_id)
        if problem is not None:
            decision = Decision("full", task_id, agent_id, revision, fp,
                                reason=problem, payload=normalized,
                                changed_sections=SECTIONS)
        elif prev is None:
            decision = Decision("full", task_id, agent_id, revision, fp,
                                reason="no_history", payload=normalized,
                                changed_sections=SECTIONS)
        elif prev["fingerprint"] == fp:
            decision = Decision("reference", task_id, agent_id, revision,
                                fp, reason="unchanged",
                                previous_fingerprint=fp)
        else:
            hashes = section_hashes(normalized)
            changed = tuple(s for s in SECTIONS
                            if hashes[s] != prev["section_hashes"][s])
            if not changed:
                # Fingerprint differs but every section hash matches:
                # stored state is inconsistent -> never trust it.
                decision = Decision(
                    "full", task_id, agent_id, revision, fp,
                    reason="record_hash_mismatch",
                    previous_fingerprint=prev["fingerprint"],
                    payload=normalized, changed_sections=SECTIONS)
            else:
                decision = Decision(
                    "incremental", task_id, agent_id, revision, fp,
                    reason="changed",
                    previous_fingerprint=prev["fingerprint"],
                    changed_sections=changed,
                    payload={s: normalized[s] for s in changed})
        log.info("ctxfp plan task=%s agent=%s action=%s reason=%s fp=%s",
                 task_id, agent_id, decision.action, decision.reason,
                 fp[:16])
        return decision

    def mark_delivered(self, task_id: str, agent_id: str,
                       bundle: Mapping[str, Any],
                       expected_fingerprint: Optional[str] = None) -> str:
        """Record a successful delivery. Returns the fingerprint."""
        task_id = self._check_id("task_id", task_id)
        agent_id = self._check_id("agent_id", agent_id)
        normalized = normalize_bundle(bundle)
        fp = fingerprint_of_normalized(normalized)
        if expected_fingerprint is not None and expected_fingerprint != fp:
            raise ValueError("fingerprint mismatch: bundle changed since plan")
        revision = normalized["version"]["context_revision"]
        hashes_json = canonical_json(section_hashes(normalized))
        checksum = _record_checksum(task_id, agent_id, revision, fp,
                                     hashes_json)
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        try:
            if self._memory_conn is not None:
                conn, close = self._memory_conn, False
            else:
                conn, close = self._connect(), True
            try:
                self._init_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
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
                    "INSERT INTO context_deliveries VALUES (?,?,?,?,?,?,?)",
                    (task_id, agent_id, canonical_json(revision), fp,
                     hashes_json, checksum, now))
                conn.execute("COMMIT")
            except sqlite3.Error:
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
                "ledger is not writable as a valid SQLite ledger") from exc
        log.info("ctxfp recorded task=%s agent=%s fp=%s",
                 task_id, agent_id, fp[:16])
        return fp

    def deliver(self, task_id: str, agent_id: str,
                bundle: Mapping[str, Any],
                send_fn: Callable[[Decision], Any]) -> Decision:
        """Plan, send (unless reference), then record -- atomically
        w.r.t. other deliveries on the same ledger.

        ``send_fn(decision)`` performs the actual (mock) injection of
        ``render_prompt(decision)`` / ``decision.payload``. It is not
        called for a reference decision. If it raises, nothing is
        recorded and the next attempt re-plans from the old state.
        """
        # Validate/scan before taking the lock or touching the ledger.
        normalize_bundle(bundle)
        with self._exclusive():
            decision = self.plan(task_id, agent_id, bundle)
            if decision.action == "reference":
                return decision
            send_fn(decision)
            self.mark_delivered(task_id, agent_id, bundle,
                                expected_fingerprint=decision.fingerprint)
            return decision
