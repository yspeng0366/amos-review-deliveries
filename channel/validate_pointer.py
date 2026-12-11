#!/usr/bin/env python3
"""Validator for the zero-cost formal-channel pointer contract v1.1.

Stdlib only. Contract: channel/CHANNEL_PROTOCOL.md (pointer section),
schema: channel/pointer.schema.json. The schema is the declarative form;
this module is the executable form and additionally enforces cross-field,
transition, replay-dedup and credential-exclusion rules JSON Schema
cannot express.

Rev2 A-1 (v1.1): every attempt carries an auditable `submission` record
{phase, attempt_id, evidence{kind, at, detail}}. claimed -> pending is legal
only with explicit not_submitted proof (phase=not_started, claim_checkpoint
evidence bound to the run, carried unchanged); last_error=null alone never
passes. Once phase is started/unknown, or the proof is missing, the only exit
is failed/SUBMISSION_UNKNOWN (retryable=false, manual UI check, no auto-resend).
v1.0 pointers have no submission record and fail closed; an in-flight v1.0
claim must be treated as SUBMISSION_UNKNOWN, never returned to pending.

Rev4 A-3: decide_action() independently fails closed — an attempted
pending pointer executes only with complete not_started proof, even if it
reached the selector without prior validate_pointer().

CLI:  python3 validate_pointer.py POINTER.json [--previous OLD.json]
Exit 0 = valid (and, with --previous, transition legal / replay-safe),
exit 1 = invalid; a JSON verdict is printed either way.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone

SCHEMA_VERSION = "1.1"
MAX_POINTER_BYTES = 16 * 1024
MAX_ARTIFACT_REFS = 32
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024      # per referenced text artifact
MAX_TOTAL_ARTIFACT_BYTES = 16 * 1024 * 1024
MAX_RESULT_BYTES = 256 * 1024
MAX_ATTEMPT = 5
CLOCK_SKEW_SECONDS = 300

STATUSES = ("pending", "claimed", "submitted", "replied", "committed", "failed")

# Legal status transitions. Same-status rewrite is handled separately as an
# idempotent no-op (identity fields must be unchanged). `committed` is
# terminal. `failed -> pending` is the only retry edge and is further
# gated on last_error.retryable and attempt < MAX_ATTEMPT.
TRANSITIONS = {
    "pending": {"claimed", "failed"},
    "claimed": {"submitted", "pending", "failed"},
    "submitted": {"replied", "failed"},
    "replied": {"committed", "failed"},
    "committed": set(),
    "failed": {"pending"},
}

ERROR_CODES = {
    # code: (retryable-by-default, recovery owner)
    "SCHEMA_INVALID": (False, "producer fixes pointer, new commit"),
    "SHA_NOT_FOUND": (False, "producer fixes delivery_sha"),
    "SHA_MISMATCH": (False, "producer re-delivers at a fixed SHA"),
    "PATH_NOT_ALLOWED": (False, "producer fixes artifact_refs"),
    "POINTER_TOO_LARGE": (False, "producer shrinks pointer"),
    "ARTIFACT_TOO_LARGE": (False, "producer splits artifact / manifest"),
    "DUPLICATE_TASK": (False, "no-op; existing run stands"),
    "LOGIN_REQUIRED": (True, "user logs in on the cloud desktop profile"),
    "UI_TIMEOUT": (True, "retry with a new run_id"),
    "UI_STRUCTURE_CHANGED": (True, "operator updates UI runner, then retry"),
    "SUBMISSION_UNKNOWN": (False, "manual check of UI session before any retry"),
    "GITHUB_READ_FAILED": (True, "retry after fetch succeeds"),
    "GITHUB_WRITE_FAILED": (True, "fetch, re-validate transition, retry <=3"),
    "RESULT_MISMATCH": (False, "new review_round; never auto-commit"),
    "WATCHER_OFFLINE": (True, "watcher restarts; pointer stays pending"),
    "INTERNAL": (True, "inspect watcher log, then retry"),
}

IDENTITY_FIELDS = ("schema_version", "task_id", "delivery_sha",
                   "review_round", "artifact_refs", "requested_at")
REQUIRED_FIELDS = IDENTITY_FIELDS + (
    "status", "run_id", "result_ref", "review_commit_sha",
    "attempt", "submission", "last_error", "updated_at")

# Submission lifecycle (Rev2 A-1). The runner persists phase=not_started at
# claim time (before any UI interaction) and phase=started as a write-ahead
# marker immediately before clicking send; only then may it record submitted.
# A crash therefore always leaves auditable evidence of how far submission
# got: not_started proves never submitted, started/unknown proves nothing
# safe and must fail closed as SUBMISSION_UNKNOWN.
SUBMISSION_PHASES = ("not_started", "started", "submitted", "unknown")
SUBMISSION_EVIDENCE_KIND = {
    "not_started": "claim_checkpoint",
    "started": "submit_started",
    "submitted": "ui_confirmed",
    "unknown": "outcome_unknown",
}
# Phases a single pointer may carry per status (validator-enforced; the
# schema mirrors what JSON Schema can express). None = submission must be
# null (no attempt yet); "any_attempted" = non-null proof/history of the
# last attempt, phase not_started only (Rev3 A-2: started/unknown/submitted
# may never sit in pending, where they would invite an auto-resend; a
# submitted history goes to manual recovery, never back to pending).
SUBMISSION_PHASES_BY_STATUS = {
    "claimed": {"not_started", "started"},
    "submitted": {"submitted"},
    "replied": {"submitted"},
    "committed": {"submitted"},
}

ALLOWED_REF_PREFIXES = ("REVIEWS/", "parallel/", "channel/", "evidence/",
                        "impl-snapshot/", "chatgpt-inbox/", "watcher/")
ALLOWED_REF_EXTS = (".md", ".txt", ".json", ".py", ".sha256")
ROOT_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.(md|txt|json)$")
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
FORBIDDEN_KEYS = {"token", "password", "secret", "api_key", "apikey",
                  "cookie", "authorization", "credential", "credentials",
                  "private_key", "access_token", "session"}
SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9._-]{16,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


def _err(errors, code, field, message):
    errors.append({"code": code, "field": field, "message": message})


def _parse_ts(value):
    if not isinstance(value, str) or not TS_RE.match(value):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _scan_secrets(obj, path, errors):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_KEYS:
                _err(errors, "SCHEMA_INVALID", f"{path}.{k}",
                     "credential-bearing field is forbidden in a pointer")
            _scan_secrets(v, f"{path}.{k}", errors)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _scan_secrets(v, f"{path}[{i}]", errors)
    elif isinstance(obj, str) and SECRET_VALUE_RE.search(obj):
        _err(errors, "SCHEMA_INVALID", path,
             "value looks like a credential; pointers never carry credentials")


def check_artifact_ref(ref):
    """Return an error string, or None if the ref is allowlisted."""
    if not isinstance(ref, str) or not (1 <= len(ref) <= 512):
        return "artifact_ref must be a string of 1..512 chars"
    if ref.startswith("https://"):
        host = ref[len("https://"):].split("/", 1)[0]
        if host not in ("github.com", "raw.githubusercontent.com"):
            return "URL artifact_ref host not allowlisted"
        if not re.search(r"/[0-9a-f]{40}(/|$)", ref):
            return "URL artifact_ref must pin a full 40-hex commit SHA"
        return None
    if "://" in ref or ref.startswith("/") or "\\" in ref:
        return "artifact_ref must be a repo-relative path or pinned https URL"
    parts = ref.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "artifact_ref must not contain empty, '.' or '..' segments"
    if not ref.endswith(ALLOWED_REF_EXTS):
        return f"artifact_ref extension not allowlisted {ALLOWED_REF_EXTS}"
    if len(parts) == 1:
        if not ROOT_REF_RE.match(ref):
            return "root-level artifact_ref name not allowlisted"
        return None
    if not ref.startswith(ALLOWED_REF_PREFIXES) and not re.match(
            r"^lane-[a-z0-9-]+/", ref):
        return f"artifact_ref prefix not allowlisted {ALLOWED_REF_PREFIXES} or lane-*/"
    return None


def validate_pointer(obj, raw_bytes=None, now=None):
    """Return a list of {code, field, message}; empty means valid."""
    errors = []
    if raw_bytes is not None and len(raw_bytes) > MAX_POINTER_BYTES:
        _err(errors, "POINTER_TOO_LARGE", "$",
             f"pointer is {len(raw_bytes)} bytes > {MAX_POINTER_BYTES}")
    if not isinstance(obj, dict):
        _err(errors, "SCHEMA_INVALID", "$", "pointer must be a JSON object")
        return errors
    _scan_secrets(obj, "$", errors)
    for field in REQUIRED_FIELDS:
        if field not in obj:
            _err(errors, "SCHEMA_INVALID", field, "required field missing")
    for field in obj:
        if field not in REQUIRED_FIELDS:
            _err(errors, "SCHEMA_INVALID", field,
                 "unknown field (schema v1.1 is strict; additive fields "
                 "require a schema_version bump)")
    if errors and any(f not in obj for f in REQUIRED_FIELDS):
        return errors

    if obj.get("schema_version") != SCHEMA_VERSION:
        _err(errors, "SCHEMA_INVALID", "schema_version",
             f"must be exactly {SCHEMA_VERSION!r}; unknown versions fail closed")
    if not isinstance(obj.get("task_id"), str) or not TASK_ID_RE.match(obj["task_id"]):
        _err(errors, "SCHEMA_INVALID", "task_id", "must match " + TASK_ID_RE.pattern)
    if not isinstance(obj.get("delivery_sha"), str) or not SHA_RE.match(obj["delivery_sha"]):
        _err(errors, "SHA_MISMATCH", "delivery_sha",
             "must be a full 40-char lowercase hex commit SHA; branch names, "
             "tags and short SHAs are rejected")
    rr = obj.get("review_round")
    if not isinstance(rr, int) or isinstance(rr, bool) or not (1 <= rr <= 999):
        _err(errors, "SCHEMA_INVALID", "review_round", "must be an integer 1..999")
    refs = obj.get("artifact_refs")
    if not isinstance(refs, list) or not (1 <= len(refs) <= MAX_ARTIFACT_REFS):
        _err(errors, "SCHEMA_INVALID", "artifact_refs",
             f"must be a list of 1..{MAX_ARTIFACT_REFS} refs")
    else:
        if len(set(map(str, refs))) != len(refs):
            _err(errors, "SCHEMA_INVALID", "artifact_refs", "refs must be unique")
        for i, ref in enumerate(refs):
            problem = check_artifact_ref(ref)
            if problem:
                _err(errors, "PATH_NOT_ALLOWED", f"artifact_refs[{i}]", problem)

    requested = _parse_ts(obj.get("requested_at"))
    updated = _parse_ts(obj.get("updated_at"))
    if requested is None:
        _err(errors, "SCHEMA_INVALID", "requested_at", "must be RFC3339 UTC (…Z)")
    if updated is None:
        _err(errors, "SCHEMA_INVALID", "updated_at", "must be RFC3339 UTC (…Z)")
    if requested and updated and updated < requested:
        _err(errors, "SCHEMA_INVALID", "updated_at", "must be >= requested_at")
    if now is not None and updated is not None:
        if (updated - now).total_seconds() > CLOCK_SKEW_SECONDS:
            _err(errors, "SCHEMA_INVALID", "updated_at",
                 f"more than {CLOCK_SKEW_SECONDS}s in the future")

    status = obj.get("status")
    if status not in STATUSES:
        _err(errors, "SCHEMA_INVALID", "status", f"must be one of {STATUSES}")
        return errors
    attempt = obj.get("attempt")
    if not isinstance(attempt, int) or isinstance(attempt, bool) \
            or not (0 <= attempt <= MAX_ATTEMPT):
        _err(errors, "SCHEMA_INVALID", "attempt",
             f"must be an integer 0..{MAX_ATTEMPT}")

    run_id, result_ref, review_sha = (obj.get("run_id"), obj.get("result_ref"),
                                      obj.get("review_commit_sha"))
    if run_id is not None and (not isinstance(run_id, str)
                               or not RUN_ID_RE.match(run_id)):
        _err(errors, "SCHEMA_INVALID", "run_id", "must be null or match " + RUN_ID_RE.pattern)
    if result_ref is not None:
        if not isinstance(result_ref, str) or not re.match(
                r"^REVIEWS/[A-Za-z0-9][A-Za-z0-9._-]*\.md$", result_ref) \
                or len(result_ref) > 512:
            _err(errors, "PATH_NOT_ALLOWED", "result_ref",
                 "must be null or a REVIEWS/*.md repo-relative path")
    if review_sha is not None and (not isinstance(review_sha, str)
                                   or not SHA_RE.match(review_sha)):
        _err(errors, "SHA_MISMATCH", "review_commit_sha",
             "must be null or a full 40-char lowercase hex commit SHA")

    # Status/field consistency: who may set what, and when completion counts.
    if status == "pending" and attempt == 0 and run_id is not None:
        _err(errors, "SCHEMA_INVALID", "run_id",
             "initial pending pointer must have run_id=null")
    if status in ("claimed", "submitted", "replied", "committed"):
        if run_id is None:
            _err(errors, "SCHEMA_INVALID", "run_id", f"status {status} requires run_id")
        if isinstance(attempt, int) and attempt < 1:
            _err(errors, "SCHEMA_INVALID", "attempt",
                 f"status {status} requires attempt >= 1")
    if status in ("pending", "claimed", "submitted"):
        if result_ref is not None or review_sha is not None:
            _err(errors, "SCHEMA_INVALID", "result_ref",
                 f"status {status} must have result_ref/review_commit_sha null; "
                 "a result exists only from replied on")
    if status in ("replied", "committed"):
        if result_ref is None or review_sha is None:
            _err(errors, "SCHEMA_INVALID", "result_ref",
                 f"status {status} requires result_ref and review_commit_sha "
                 "(committed additionally requires Muse read-back verification)")

    submission = obj.get("submission")
    phase = None
    if submission is not None:
        if not isinstance(submission, dict) or set(submission) != {
                "phase", "attempt_id", "evidence"}:
            _err(errors, "SCHEMA_INVALID", "submission",
                 "must be null or {phase, attempt_id, evidence} exactly")
            submission = None
        else:
            phase = submission["phase"]
            if phase not in SUBMISSION_PHASES:
                _err(errors, "SCHEMA_INVALID", "submission.phase",
                     f"must be one of {SUBMISSION_PHASES}")
                phase = None
            if submission["attempt_id"] != run_id or run_id is None:
                _err(errors, "SCHEMA_INVALID", "submission.attempt_id",
                     "must equal run_id: proof is bound to this attempt, "
                     "evidence from another run proves nothing")
            evidence = submission["evidence"]
            if not isinstance(evidence, dict) or set(evidence) != {
                    "kind", "at", "detail"}:
                _err(errors, "SCHEMA_INVALID", "submission.evidence",
                     "must be {kind, at, detail} exactly")
            else:
                if phase is not None and evidence["kind"] != \
                        SUBMISSION_EVIDENCE_KIND[phase]:
                    _err(errors, "SCHEMA_INVALID", "submission.evidence.kind",
                         f"phase {phase} requires kind "
                         f"{SUBMISSION_EVIDENCE_KIND[phase]!r}")
                if _parse_ts(evidence["at"]) is None:
                    _err(errors, "SCHEMA_INVALID", "submission.evidence.at",
                         "must be RFC3339 UTC (\u2026Z)")
                if not isinstance(evidence["detail"], str) or not (
                        1 <= len(evidence["detail"]) <= 2000):
                    _err(errors, "SCHEMA_INVALID", "submission.evidence.detail",
                         "must be a string of 1..2000 chars, no credentials/"
                         "session data")
    # Phase/status consistency: a missing proof on an attempted pointer is
    # exactly the A-1 hole, so it is invalid here, not just in transitions.
    if status == "pending" and attempt == 0 and submission is not None:
        _err(errors, "SCHEMA_INVALID", "submission",
             "initial pending pointer must have submission=null")
    if status == "pending" and isinstance(attempt, int) and attempt >= 1:
        if submission is None:
            _err(errors, "SCHEMA_INVALID", "submission",
                 "pending after an attempt must carry that attempt's "
                 "submission record (not_started proof only, Rev3 A-2)")
        elif phase != "not_started":
            _err(errors, "SUBMISSION_UNKNOWN", "submission.phase",
                 f"phase {phase} may never sit in pending; only an "
                 "explicit not_started proof may, anything else (started/"
                 "unknown/submitted) is manual recovery, never auto-resent")
    if status in SUBMISSION_PHASES_BY_STATUS:
        if submission is None:
            _err(errors, "SCHEMA_INVALID", "submission",
                 f"status {status} requires a submission record; without "
                 "proof the submission state is unknown (SUBMISSION_UNKNOWN)")
        elif phase is not None and phase not in \
                SUBMISSION_PHASES_BY_STATUS[status]:
            _err(errors, "SCHEMA_INVALID", "submission.phase",
                 f"status {status} requires phase in "
                 f"{sorted(SUBMISSION_PHASES_BY_STATUS[status])}, got {phase}")
    if status == "failed" and run_id is not None and submission is None:
        _err(errors, "SCHEMA_INVALID", "submission",
             "failed after a claim must carry the submission record; a "
             "missing proof must be recorded as phase=unknown")
    if phase == "started" and status != "claimed":
        _err(errors, "SCHEMA_INVALID", "submission.phase",
             "phase started is only valid while claimed; afterwards it "
             "becomes submitted or unknown")
    if phase == "unknown" and status != "failed":
        _err(errors, "SUBMISSION_UNKNOWN", "submission.phase",
             "phase unknown is only valid as failed/SUBMISSION_UNKNOWN")

    last_error = obj.get("last_error")
    if status == "failed" and last_error is None:
        _err(errors, "SCHEMA_INVALID", "last_error", "failed requires last_error")
    if last_error is not None:
        if not isinstance(last_error, dict) or set(last_error) != {
                "code", "message", "at", "retryable"}:
            _err(errors, "SCHEMA_INVALID", "last_error",
                 "must be null or {code, message, at, retryable} exactly")
        else:
            if last_error["code"] not in ERROR_CODES:
                _err(errors, "SCHEMA_INVALID", "last_error.code",
                     f"must be one of {sorted(ERROR_CODES)}")
            if not isinstance(last_error["message"], str) \
                    or not (1 <= len(last_error["message"]) <= 500):
                _err(errors, "SCHEMA_INVALID", "last_error.message",
                     "must be a string of 1..500 chars, no credentials/session data")
            if _parse_ts(last_error["at"]) is None:
                _err(errors, "SCHEMA_INVALID", "last_error.at", "must be RFC3339 UTC (…Z)")
            if not isinstance(last_error["retryable"], bool):
                _err(errors, "SCHEMA_INVALID", "last_error.retryable", "must be boolean")
    if isinstance(last_error, dict) and \
            last_error.get("code") == "SUBMISSION_UNKNOWN":
        if status != "failed" or phase != "unknown":
            _err(errors, "SUBMISSION_UNKNOWN", "last_error.code",
                 "SUBMISSION_UNKNOWN requires status=failed and "
                 "submission.phase=unknown")
        if last_error.get("retryable") is not False:
            _err(errors, "SUBMISSION_UNKNOWN", "last_error.retryable",
                 "SUBMISSION_UNKNOWN is never retryable; manual UI check, "
                 "then a new review_round")
    if phase == "unknown" and not (isinstance(last_error, dict)
                                   and last_error.get("code")
                                   == "SUBMISSION_UNKNOWN"):
        _err(errors, "SUBMISSION_UNKNOWN", "last_error",
             "phase unknown requires last_error SUBMISSION_UNKNOWN")
    return errors


def dedup_key(pointer):
    """Immutable task-version identity; replay of this key never re-executes."""
    return (pointer["task_id"], pointer["delivery_sha"], pointer["review_round"])


def decide_action(pointer, seen_keys):
    """Watcher decision for a freshly observed pointer.

    seen_keys: dedup keys this watcher (persistently) already claimed.
    Returns EXECUTE only for a pending pointer whose key was never claimed
    and whose attempt state is provably safe to (re)submit; every replay,
    every non-pending status, and every unproven/malformed attempt state
    is a no-op SKIP.

    Rev4 A-3: this selector fails closed on its own, without relying on
    validate_pointer() having run first. attempt == 0 executes only with
    submission null; attempt >= 1 executes only with a complete
    not_started proof (_has_not_submitted_proof: full structure,
    attempt_id bound to run_id, claim_checkpoint evidence, valid
    timestamp/detail). Missing, malformed, or misbound proof returns
    SKIP_INVALID_OR_UNPROVEN; a started/submitted/unknown phase keeps the
    distinct SKIP_SUBMITTED_HISTORY. Malformed attempt values (non-int,
    bool, negative, > MAX_ATTEMPT, missing) also fail closed.
    """
    if not isinstance(pointer, dict):
        return "SKIP_INVALID_OR_UNPROVEN"
    # Identity fields must be well-typed before they form a dedup key:
    # a present-but-unhashable value (e.g. task_id as a list) must fail
    # closed cleanly, never raise out of the selector (Rev4 review note).
    task_id = pointer.get("task_id")
    delivery_sha = pointer.get("delivery_sha")
    review_round = pointer.get("review_round")
    if not (isinstance(task_id, str) and task_id
            and isinstance(delivery_sha, str) and delivery_sha
            and isinstance(review_round, int)
            and not isinstance(review_round, bool)
            and 1 <= review_round <= 999):
        return "SKIP_INVALID_OR_UNPROVEN"
    key = (task_id, delivery_sha, review_round)
    try:
        seen = key in seen_keys
        # Stage3 stale-round pin: review_round is monotonic per task_id.
        # A pending pointer from an older round than any round already
        # claimed for the same task is a replay of superseded work, even
        # if its exact (task_id, delivery_sha, review_round) key was
        # never seen (e.g. r1 re-delivered after r2 completed, with a
        # different delivery_sha). Fail closed as SKIP_REPLAY.
        stale = any(
            isinstance(k, tuple) and len(k) == 3 and k[0] == task_id
            and isinstance(k[2], int) and not isinstance(k[2], bool)
            and k[2] > review_round
            for k in seen_keys
        )
    except TypeError:
        return "SKIP_INVALID_OR_UNPROVEN"
    if seen or stale:
        return "SKIP_REPLAY"
    if pointer.get("status") != "pending":
        return "SKIP_NOT_PENDING"
    attempt = pointer.get("attempt")
    if not isinstance(attempt, int) or isinstance(attempt, bool) \
            or not (0 <= attempt <= MAX_ATTEMPT):
        return "SKIP_INVALID_OR_UNPROVEN"
    submission = pointer.get("submission")
    phase = submission.get("phase") if isinstance(submission, dict) else None
    if phase is not None and phase != "not_started":
        return "SKIP_SUBMITTED_HISTORY"
    if attempt == 0:
        if submission is not None:
            return "SKIP_INVALID_OR_UNPROVEN"
        return "EXECUTE"
    if not _has_not_submitted_proof(pointer):
        return "SKIP_INVALID_OR_UNPROVEN"
    return "EXECUTE"


def _submission_phase(pointer):
    submission = pointer.get("submission")
    if isinstance(submission, dict):
        return submission.get("phase")
    return None


def _has_not_submitted_proof(pointer):
    """Explicit auditable proof this attempt never reached the UI.

    Requires the full record, phase=not_started, claim_checkpoint evidence,
    and attempt_id bound to the pointer's own run_id. last_error=null, a
    missing record, or another run's evidence prove nothing.
    """
    submission = pointer.get("submission")
    if not isinstance(submission, dict) or set(submission) != {
            "phase", "attempt_id", "evidence"}:
        return False
    evidence = submission.get("evidence")
    return (
        submission.get("phase") == "not_started"
        and pointer.get("run_id") is not None
        and submission.get("attempt_id") == pointer.get("run_id")
        and isinstance(evidence, dict)
        and set(evidence) == {"kind", "at", "detail"}
        and evidence.get("kind") == "claim_checkpoint"
        and _parse_ts(evidence.get("at")) is not None
        and isinstance(evidence.get("detail"), str)
        and 1 <= len(evidence["detail"]) <= 2000)



def validate_transition(old, new):
    """Return error list for old -> new pointer rewrite (both pre-validated)."""
    errors = []
    for field in IDENTITY_FIELDS:
        if old.get(field) != new.get(field):
            _err(errors, "SCHEMA_INVALID", field,
                 "identity field is immutable for a task version; "
                 "a changed delivery needs a new review_round/task_id")
    old_u, new_u = _parse_ts(old.get("updated_at")), _parse_ts(new.get("updated_at"))
    if old_u and new_u and new_u < old_u:
        _err(errors, "SCHEMA_INVALID", "updated_at", "must not go backwards")
    src, dst = old.get("status"), new.get("status")
    if src == dst:
        # Idempotent rewrite: allowed only if nothing material changed.
        # Sole exception: within claimed, the submission write-ahead marker
        # may advance not_started -> started (persisted immediately before
        # clicking send). Phase never moves backwards, and the proof record
        # is never dropped or rebound to another attempt.
        for field in ("run_id", "result_ref", "review_commit_sha", "attempt"):
            if old.get(field) != new.get(field):
                _err(errors, "SCHEMA_INVALID", field,
                     f"same-status rewrite must not change {field}")
        if old.get("submission") != new.get("submission"):
            if not (src == "claimed"
                    and _submission_phase(old) == "not_started"
                    and _submission_phase(new) == "started"
                    and (new.get("submission") or {}).get("attempt_id")
                    == old.get("run_id")):
                _err(errors, "SCHEMA_INVALID", "submission",
                     "same-status rewrite may only advance claimed "
                     "submission not_started -> started; phase is monotonic "
                     "and proof is never dropped or rewritten")
        return errors
    if dst not in TRANSITIONS.get(src, set()):
        _err(errors, "SCHEMA_INVALID", "status",
             f"illegal transition {src} -> {dst}; legal: "
             f"{sorted(TRANSITIONS.get(src, set())) or 'none (terminal)'}")
        return errors
    if src == "pending" and dst == "claimed":
        if new.get("attempt") != old.get("attempt", 0) + 1:
            _err(errors, "SCHEMA_INVALID", "attempt",
                 "claim must increment attempt by exactly 1")
        if not new.get("run_id") or new.get("run_id") == old.get("run_id"):
            _err(errors, "SCHEMA_INVALID", "run_id",
                 "each claim needs a fresh run_id")
        if not _has_not_submitted_proof(new):
            _err(errors, "SCHEMA_INVALID", "submission",
                 "claim must persist not_submitted proof (phase=not_started, "
                 "claim_checkpoint evidence, attempt_id=run_id) before any "
                 "UI interaction")
    if src in ("claimed", "submitted", "replied") and new.get("run_id") != old.get("run_id"):
        _err(errors, "SCHEMA_INVALID", "run_id",
             "run_id is immutable within an attempt")
    if src == "claimed" and dst == "pending":
        # Rev2 A-1: only a claim with explicit auditable not_submitted proof
        # may return to pending. last_error=null is not proof. Once phase
        # is started/unknown, or the proof is missing/altered, the outcome
        # is unknowable: fail closed as SUBMISSION_UNKNOWN, never auto-resend.
        if not _has_not_submitted_proof(old):
            _err(errors, "SUBMISSION_UNKNOWN", "submission",
                 "claimed -> pending requires not_submitted proof "
                 "(phase=not_started claim_checkpoint bound to run_id); "
                 f"old phase={_submission_phase(old)!r} has none, so the "
                 "only exit is failed/SUBMISSION_UNKNOWN with manual UI "
                 "check, never an automatic return to pending")
        if new.get("submission") != old.get("submission"):
            _err(errors, "SCHEMA_INVALID", "submission",
                 "not_submitted proof must be carried into pending "
                 "unchanged; dropping or rewriting it destroys the audit "
                 "trail")
        if (new.get("last_error") or {}).get("code") == "SUBMISSION_UNKNOWN":
            _err(errors, "SCHEMA_INVALID", "status",
                 "SUBMISSION_UNKNOWN must go to failed, never back to pending")
    if src == "claimed" and dst == "submitted":
        # Write-ahead: the started marker must already be persisted before
        # the click, so a crash after clicking can never look unsubmitted.
        if _submission_phase(old) != "started":
            _err(errors, "SCHEMA_INVALID", "submission.phase",
                 "claimed -> submitted requires the persisted write-ahead "
                 "marker phase=started first (same-status advance), then "
                 "phase=submitted on UI confirmation")
        if _submission_phase(new) != "submitted" or \
                (new.get("submission") or {}).get("attempt_id") \
                != old.get("run_id"):
            _err(errors, "SCHEMA_INVALID", "submission",
                 "submitted must record phase=submitted bound to run_id")
    if src == "claimed" and dst == "failed":
        old_phase = _submission_phase(old)
        new_code = (new.get("last_error") or {}).get("code")
        if old_phase == "not_started" and _has_not_submitted_proof(old):
            if new.get("submission") != old.get("submission"):
                _err(errors, "SCHEMA_INVALID", "submission",
                     "failing a never-submitted claim must preserve its "
                     "not_submitted proof unchanged")
        elif not (new_code == "SUBMISSION_UNKNOWN"
                  and _submission_phase(new) == "unknown"
                  and (new.get("last_error") or {}).get("retryable") is False):
            _err(errors, "SUBMISSION_UNKNOWN", "status",
                 f"claim with submission phase={old_phase!r} (started, "
                 "unknown, or missing proof) may only fail as "
                 "SUBMISSION_UNKNOWN (phase=unknown, retryable=false); "
                 "no retryable error may reopen it for auto-resend")
    if src == "failed" and dst == "pending":
        err = old.get("last_error") or {}
        # Rev3 A-2: only a provably never-submitted attempt (not_started
        # proof carried unchanged) or a never-claimed pointer may reopen.
        # submitted history in particular must never return to pending,
        # whatever last_error.retryable claims; post-submission writeback
        # failure is manual recovery, not a new UI send.
        never_claimed = old.get("run_id") is None and \
            old.get("submission") is None
        if err.get("code") == "SUBMISSION_UNKNOWN" or \
                not (never_claimed or _has_not_submitted_proof(old)):
            _err(errors, "SUBMISSION_UNKNOWN", "submission",
                 "failed -> pending requires explicit not_submitted proof "
                 "(phase=not_started); submitted/started/unknown/unproven "
                 f"history (old phase={_submission_phase(old)!r}) never "
                 "returns to pending, whatever last_error.retryable "
                 "claims; manual UI check, then a new review_round")
        if new.get("submission") != old.get("submission"):
            _err(errors, "SCHEMA_INVALID", "submission",
                 "submission record must be carried into pending unchanged")
        if not err.get("retryable"):
            _err(errors, "SCHEMA_INVALID", "status",
                 f"last_error {err.get('code')} is not retryable; "
                 "recovery is a new review_round/task_id, not a retry")
        if old.get("attempt", 0) >= MAX_ATTEMPT:
            _err(errors, "SCHEMA_INVALID", "attempt",
                 f"attempt budget {MAX_ATTEMPT} exhausted; manual recovery only")
    if (src, dst) not in (("pending", "claimed"), ("claimed", "pending"),
                          ("claimed", "submitted"), ("claimed", "failed"),
                          ("failed", "pending")) \
            and new.get("submission") != old.get("submission"):
        _err(errors, "SCHEMA_INVALID", "submission",
             "submission record is immutable on this transition; it is "
             "installed at claim, advanced write-ahead, and never dropped "
             "or rewritten")
    if src == "replied" and dst == "committed":
        if new.get("result_ref") != old.get("result_ref") \
                or new.get("review_commit_sha") != old.get("review_commit_sha"):
            _err(errors, "RESULT_MISMATCH", "result_ref",
                 "committed must confirm the exact replied result; "
                 "changing it requires a new review_round")
    return errors


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    previous = None
    if "--previous" in argv:
        previous = argv[argv.index("--previous") + 1]
        args = [a for a in args if a != previous]
    if len(args) != 1:
        print(json.dumps({"ok": False, "errors": [
            {"code": "SCHEMA_INVALID", "field": "$",
             "message": "usage: validate_pointer.py POINTER.json [--previous OLD.json]"}]}))
        return 1
    with open(args[0], "rb") as fh:
        raw = fh.read()
    try:
        pointer = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        print(json.dumps({"ok": False, "errors": [
            {"code": "SCHEMA_INVALID", "field": "$", "message": f"not JSON: {exc}"}]}))
        return 1
    errors = validate_pointer(pointer, raw_bytes=raw,
                              now=datetime.now(timezone.utc))
    action = None
    if previous and not errors:
        with open(previous, "rb") as fh:
            old = json.loads(fh.read())
        errors += validate_pointer(old)
        if not errors:
            errors += validate_transition(old, pointer)
    if not errors and isinstance(pointer, dict):
        action = decide_action(pointer, seen_keys=set())
    print(json.dumps({"ok": not errors, "action_if_unseen": action,
                      "errors": errors}, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
