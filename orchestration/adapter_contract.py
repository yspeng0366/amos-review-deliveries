#!/usr/bin/env python3
"""AMOS P2-B: transport adapter unified state contract (Mock / offline).

Taskbook: ``REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md`` section 5.

Every transport adapter (official API / visible UI / CLI) reports task
progress as an immutable :class:`AdapterResult` snapshot in one of six
states::

    not_started | submitted | response_observed | completed | failed
    | submission_unknown

Contract rules enforced here (fail-closed, pure standard library):

- Identity is ``provider`` + ``account_key`` + ``task_id`` + ``run_id``.
  ``account_key`` is a non-credential identity label only (e.g.
  ``"worker-3"``); credential-shaped labels/values are rejected whole
  and never echoed back in error messages.  The credential-shape rules
  are aligned with ``channel/validate_pointer.py`` and
  ``orchestration/context_fingerprint.py``.
- Evidence is monotonic with state: ``submitted`` requires submission
  evidence; ``response_observed`` additionally requires response
  evidence; ``completed`` additionally requires at least one completion
  signal.  Evidence kinds must match the transport kind (an API ack is
  not UI proof and vice versa; ``artifact_observed`` is the only
  transport-agnostic completion signal).
- ``submission_unknown`` means a submission was *attempted* but no
  proof of acceptance exists: submission/response evidence and
  completion signals must all be absent, ``error_class`` is
  ``submission_unknown`` and ``retryability`` is ``manual_reconcile``.
  It may only move to ``response_observed`` / ``completed`` /
  ``failed`` when reconciliation produces evidence -- never back to
  ``submitted`` or ``not_started``, so an automatic resend (or account
  switch) can never be justified by this state.  A reconciled
  submitted-but-still-pending task stays ``submission_unknown`` until
  response/completion/failure evidence exists; that conservatism is
  intentional.
- ``completed`` and ``failed`` are terminal: no outgoing transition,
  not even a self-transition.  Exact-duplicate terminal replays must
  be deduplicated by the caller before transition validation.
  A retryable ``failed`` run is retried as a *new* ``run_id``, never
  by transitioning out of ``failed``.
- Once submission is confirmed (``submitted`` / ``response_observed``)
  the state can never regress to ``submission_unknown`` or
  ``not_started``.
- Across snapshots of one run, identity, transport kind, evidence and
  the attempted/submitted/response timestamps are immutable, and
  ``observed_at`` never moves backwards.
- ``error_class`` is non-``none`` only for ``failed`` /
  ``submission_unknown``; ``failed`` always carries a real error class
  whose ``retryability`` must match the canonical mapping (unknown
  errors fail closed as not retryable).  Pre-submit error classes
  (auth/forbidden/rate-limit/quota/invalid-request/pre-submit network
  or timeout) must not carry submission or response evidence.
- All timestamps are timezone-aware and ordered:
  attempted <= submitted <= submission evidence <= response observed
  <= response evidence <= completion signal <= terminal <= observed
  (each link checked when both sides are present).

Boundary: Mock/offline only.  Nothing here connects a real account,
injects a credential, or touches production.  Only authorized, public
or user-approved channels may implement this contract; UI automation
must stay visible and auditable (taskbook section 5).
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from types import MappingProxyType
from typing import Dict, FrozenSet, Mapping, Optional, Protocol, Tuple

__all__ = [
    "ALLOWED_TRANSITIONS",
    "AdapterErrorClass",
    "AdapterResult",
    "AdapterState",
    "ContractValidationError",
    "CredentialShapedError",
    "Evidence",
    "EvidenceKind",
    "InvalidTransitionError",
    "MockTransportAdapter",
    "Retryability",
    "TransportAdapter",
    "TransportKind",
    "can_transition",
    "default_retryability",
    "is_terminal",
    "validate_transition",
]


class ContractValidationError(ValueError):
    """An adapter result violates the unified state contract."""


class CredentialShapedError(ContractValidationError):
    """A field carries a credential-shaped label/value; rejected whole.

    Messages name the field only, never the offending value.
    """


class InvalidTransitionError(ContractValidationError):
    """A snapshot sequence violates the state machine / immutability."""


class AdapterState(str, Enum):
    NOT_STARTED = "not_started"
    SUBMITTED = "submitted"
    RESPONSE_OBSERVED = "response_observed"
    COMPLETED = "completed"
    FAILED = "failed"
    SUBMISSION_UNKNOWN = "submission_unknown"


class TransportKind(str, Enum):
    OFFICIAL_API = "official_api"
    VISIBLE_UI = "visible_ui"
    CLI = "cli"


class AdapterErrorClass(str, Enum):
    NONE = "none"
    RATE_LIMITED = "rate_limited"
    QUOTA_EXHAUSTED = "quota_exhausted"
    AUTH_FAILED = "auth_failed"
    FORBIDDEN = "forbidden"
    TRANSIENT = "transient"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    NETWORK_PRE_SUBMIT = "network_pre_submit"
    TIMEOUT_PRE_SUBMIT = "timeout_pre_submit"
    INVALID_REQUEST = "invalid_request"
    SUBMISSION_UNKNOWN = "submission_unknown"
    UNKNOWN_ERROR = "unknown_error"


class Retryability(str, Enum):
    NOT_APPLICABLE = "not_applicable"
    RETRYABLE = "retryable"            # new run_id only; never resend in place
    NOT_RETRYABLE = "not_retryable"
    MANUAL_RECONCILE = "manual_reconcile"  # submission_unknown; no auto resend


class EvidenceKind(str, Enum):
    # Submission evidence: proof the transport accepted the submission.
    API_ACK = "api_ack"
    UI_CONFIRMED = "ui_confirmed"
    CLI_ACCEPTED = "cli_accepted"
    # Response evidence: proof a response was observed.
    API_RESPONSE = "api_response"
    UI_RESPONSE = "ui_response"
    CLI_OUTPUT = "cli_output"
    # Completion signals.
    API_TERMINAL = "api_terminal"
    UI_COMPLETION = "ui_completion"
    CLI_EXIT = "cli_exit"
    ARTIFACT_OBSERVED = "artifact_observed"


_SUBMISSION_KINDS: Mapping[TransportKind, FrozenSet[EvidenceKind]] = MappingProxyType({
    TransportKind.OFFICIAL_API: frozenset({EvidenceKind.API_ACK}),
    TransportKind.VISIBLE_UI: frozenset({EvidenceKind.UI_CONFIRMED}),
    TransportKind.CLI: frozenset({EvidenceKind.CLI_ACCEPTED}),
})
_RESPONSE_KINDS: Mapping[TransportKind, FrozenSet[EvidenceKind]] = MappingProxyType({
    TransportKind.OFFICIAL_API: frozenset({EvidenceKind.API_RESPONSE}),
    TransportKind.VISIBLE_UI: frozenset({EvidenceKind.UI_RESPONSE}),
    TransportKind.CLI: frozenset({EvidenceKind.CLI_OUTPUT}),
})
_COMPLETION_KINDS: Mapping[TransportKind, FrozenSet[EvidenceKind]] = MappingProxyType({
    TransportKind.OFFICIAL_API: frozenset(
        {EvidenceKind.API_TERMINAL, EvidenceKind.ARTIFACT_OBSERVED}),
    TransportKind.VISIBLE_UI: frozenset(
        {EvidenceKind.UI_COMPLETION, EvidenceKind.ARTIFACT_OBSERVED}),
    TransportKind.CLI: frozenset(
        {EvidenceKind.CLI_EXIT, EvidenceKind.ARTIFACT_OBSERVED}),
})

# Errors that definitively happened before any submission was accepted.
_PRE_SUBMIT_ERRORS = frozenset({
    AdapterErrorClass.RATE_LIMITED,
    AdapterErrorClass.QUOTA_EXHAUSTED,
    AdapterErrorClass.AUTH_FAILED,
    AdapterErrorClass.FORBIDDEN,
    AdapterErrorClass.NETWORK_PRE_SUBMIT,
    AdapterErrorClass.TIMEOUT_PRE_SUBMIT,
    AdapterErrorClass.INVALID_REQUEST,
})
# Canonical retryability for a definitively failed run.  Anything not
# listed (auth/forbidden/invalid/unknown) fails closed as not retryable.
_RETRYABLE_ERRORS = frozenset({
    AdapterErrorClass.RATE_LIMITED,
    AdapterErrorClass.QUOTA_EXHAUSTED,
    AdapterErrorClass.TRANSIENT,
    AdapterErrorClass.PROVIDER_UNAVAILABLE,
    AdapterErrorClass.NETWORK_PRE_SUBMIT,
    AdapterErrorClass.TIMEOUT_PRE_SUBMIT,
})

ALLOWED_TRANSITIONS: Mapping[AdapterState, FrozenSet[AdapterState]] = MappingProxyType({
    AdapterState.NOT_STARTED: frozenset({
        AdapterState.NOT_STARTED, AdapterState.SUBMITTED,
        AdapterState.RESPONSE_OBSERVED, AdapterState.COMPLETED,
        AdapterState.FAILED, AdapterState.SUBMISSION_UNKNOWN,
    }),
    AdapterState.SUBMITTED: frozenset({
        AdapterState.SUBMITTED, AdapterState.RESPONSE_OBSERVED,
        AdapterState.COMPLETED, AdapterState.FAILED,
    }),
    AdapterState.RESPONSE_OBSERVED: frozenset({
        AdapterState.RESPONSE_OBSERVED, AdapterState.COMPLETED,
        AdapterState.FAILED,
    }),
    AdapterState.COMPLETED: frozenset(),
    AdapterState.FAILED: frozenset(),
    # Reconciliation may only surface evidence-bearing states.  No edge
    # to SUBMITTED / NOT_STARTED: unknown never justifies a resend.
    AdapterState.SUBMISSION_UNKNOWN: frozenset({
        AdapterState.SUBMISSION_UNKNOWN, AdapterState.RESPONSE_OBSERVED,
        AdapterState.COMPLETED, AdapterState.FAILED,
    }),
})

_TERMINAL = frozenset({AdapterState.COMPLETED, AdapterState.FAILED})


def is_terminal(state: AdapterState) -> bool:
    if not isinstance(state, AdapterState):
        raise TypeError("state must be an AdapterState")
    return state in _TERMINAL


def can_transition(previous: AdapterState, current: AdapterState) -> bool:
    if not isinstance(previous, AdapterState) \
            or not isinstance(current, AdapterState):
        raise TypeError("states must be AdapterState values")
    return current in ALLOWED_TRANSITIONS[previous]


def default_retryability(state: AdapterState,
                         error_class: AdapterErrorClass) -> Retryability:
    """Canonical retryability for a (state, error_class) pair."""
    if not isinstance(state, AdapterState):
        raise TypeError("state must be an AdapterState")
    if not isinstance(error_class, AdapterErrorClass):
        raise TypeError("error_class must be an AdapterErrorClass")
    if state is AdapterState.SUBMISSION_UNKNOWN:
        return Retryability.MANUAL_RECONCILE
    if state is AdapterState.FAILED:
        return (Retryability.RETRYABLE if error_class in _RETRYABLE_ERRORS
                else Retryability.NOT_RETRYABLE)
    return Retryability.NOT_APPLICABLE


# --- field validation helpers ------------------------------------------------

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$")
# Aligned with channel/validate_pointer.py SECRET_VALUE_RE, extended the
# same way as orchestration/context_fingerprint.py, plus key=value shapes.
_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{16,}"
    r"|Bearer\s+[A-Za-z0-9._-]{16,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?i:password|passwd|secret|api[_-]?key|access[_-]?token"
    r"|auth[_-]?token|cookie|authorization)\s*[:=])")
_FORBIDDEN_LABELS = {
    "token", "password", "passwd", "secret", "api_key", "apikey",
    "cookie", "authorization", "credential", "credentials",
    "private_key", "access_token", "refresh_token", "session",
    "client_secret", "auth_token", "bearer", "ssh_key",
}
_FORBIDDEN_SUFFIXES = ("_token", "_secret", "_password", "_api_key",
                       "_private_key", "_credential", "_credentials")


def _check_no_credential(name: str, value: str) -> None:
    if _SECRET_VALUE_RE.search(value):
        raise CredentialShapedError(
            f"credential-shaped value rejected in {name}")


def _validate_identity(name: str, value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if value != value.strip() or not _ID_RE.match(value):
        raise ContractValidationError(
            f"{name} must be a 1..128 char identity label "
            "([A-Za-z0-9] then [A-Za-z0-9._:@/-])")
    _check_no_credential(name, value)
    norm = value.lower().replace("-", "_").replace(" ", "_")
    if norm in _FORBIDDEN_LABELS or norm.endswith(_FORBIDDEN_SUFFIXES):
        raise CredentialShapedError(
            f"credential-shaped label rejected in {name}")
    return value


def _validate_text(name: str, value: object, max_len: int) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value.strip() or len(value) > max_len:
        raise ContractValidationError(
            f"{name} must be non-empty and at most {max_len} chars")
    _check_no_credential(name, value)
    return value


def _validate_aware(name: str, value: object) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ContractValidationError(f"{name} must be timezone-aware")
    return value


def _optional_aware(name: str, value: object) -> Optional[datetime]:
    if value is None:
        return None
    return _validate_aware(name, value)


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_ts(name: str, value: object) -> datetime:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be an ISO timestamp string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ContractValidationError(
            f"{name} must be a valid ISO timestamp") from None
    return _validate_aware(name, parsed)


def _parse_enum(enum_cls, name: str, value: object):
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    try:
        return enum_cls(value)
    except ValueError:
        raise ContractValidationError(
            f"{name} is not a known {enum_cls.__name__} value") from None


@dataclass(frozen=True)
class Evidence:
    """One piece of submission/response/completion evidence.

    ``detail`` is a short human-auditable note (never a credential);
    ``reference`` is an optional opaque pointer (e.g. a message or
    artifact id), also credential-free.
    """

    kind: EvidenceKind
    observed_at: datetime
    detail: str
    reference: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, EvidenceKind):
            raise TypeError("kind must be an EvidenceKind")
        _validate_aware("evidence.observed_at", self.observed_at)
        _validate_text("evidence.detail", self.detail, 500)
        if self.reference is not None:
            _validate_text("evidence.reference", self.reference, 256)

    def to_dict(self) -> Dict[str, object]:
        return {
            "kind": self.kind.value,
            "observed_at": _iso(self.observed_at),
            "detail": self.detail,
            "reference": self.reference,
        }

    @classmethod
    def from_dict(cls, data: object) -> "Evidence":
        if not isinstance(data, dict):
            raise TypeError("evidence must be a dict")
        if set(data) != {"kind", "observed_at", "detail", "reference"}:
            raise ContractValidationError(
                "evidence must have exactly kind/observed_at/detail/reference")
        reference = data["reference"]
        if reference is not None and not isinstance(reference, str):
            raise TypeError("evidence.reference must be a string or None")
        return cls(
            kind=_parse_enum(EvidenceKind, "evidence.kind", data["kind"]),
            observed_at=_parse_ts("evidence.observed_at", data["observed_at"]),
            detail=data["detail"],
            reference=reference,
        )


@dataclass(frozen=True)
class AdapterResult:
    """One immutable progress snapshot returned by a transport adapter."""

    provider: str
    account_key: str          # non-credential identity label only
    task_id: str
    run_id: str
    transport_kind: TransportKind
    state: AdapterState
    observed_at: datetime
    submission_attempted_at: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    response_observed_at: Optional[datetime] = None
    terminal_at: Optional[datetime] = None
    submission_evidence: Optional[Evidence] = None
    response_evidence: Optional[Evidence] = None
    completion_signals: Tuple[Evidence, ...] = ()
    error_class: AdapterErrorClass = AdapterErrorClass.NONE
    retryability: Retryability = Retryability.NOT_APPLICABLE

    def __post_init__(self) -> None:
        for name in ("provider", "account_key", "task_id", "run_id"):
            _validate_identity(name, getattr(self, name))
        if not isinstance(self.transport_kind, TransportKind):
            raise TypeError("transport_kind must be a TransportKind")
        if not isinstance(self.state, AdapterState):
            raise TypeError("state must be an AdapterState")
        if not isinstance(self.error_class, AdapterErrorClass):
            raise TypeError("error_class must be an AdapterErrorClass")
        if not isinstance(self.retryability, Retryability):
            raise TypeError("retryability must be a Retryability")
        _validate_aware("observed_at", self.observed_at)
        for name in ("submission_attempted_at", "submitted_at",
                     "response_observed_at", "terminal_at"):
            _optional_aware(name, getattr(self, name))
        for name in ("submission_evidence", "response_evidence"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, Evidence):
                raise TypeError(f"{name} must be Evidence or None")
        signals = self.completion_signals
        if isinstance(signals, list):
            signals = tuple(signals)
            object.__setattr__(self, "completion_signals", signals)
        if not isinstance(signals, tuple) \
                or not all(isinstance(s, Evidence) for s in signals):
            raise TypeError("completion_signals must be a tuple of Evidence")
        if len(signals) > 8:
            raise ContractValidationError(
                "completion_signals must contain at most 8 signals")
        if len(set(signals)) != len(signals):
            raise ContractValidationError(
                "completion_signals must not contain duplicates")
        self._validate_evidence_kinds()
        self._validate_state_shape()
        self._validate_error_shape()
        self._validate_timestamp_order()

    # -- shape checks ------------------------------------------------------

    def _validate_evidence_kinds(self) -> None:
        checks = (
            ("submission_evidence", self.submission_evidence,
             _SUBMISSION_KINDS[self.transport_kind]),
            ("response_evidence", self.response_evidence,
             _RESPONSE_KINDS[self.transport_kind]),
        )
        for name, evidence, allowed in checks:
            if evidence is not None and evidence.kind not in allowed:
                raise ContractValidationError(
                    f"{name}.kind {evidence.kind.value} does not match "
                    f"transport_kind {self.transport_kind.value}")
        for signal in self.completion_signals:
            if signal.kind not in _COMPLETION_KINDS[self.transport_kind]:
                raise ContractValidationError(
                    f"completion signal kind {signal.kind.value} does not "
                    f"match transport_kind {self.transport_kind.value}")

    def _require(self, condition: bool, message: str) -> None:
        if not condition:
            raise ContractValidationError(
                f"state {self.state.value}: {message}")

    def _validate_state_shape(self) -> None:
        s = self.state
        has_sub = self.submission_evidence is not None
        has_resp = self.response_evidence is not None
        has_done = bool(self.completion_signals)
        if s is AdapterState.NOT_STARTED:
            self._require(not has_sub and not has_resp and not has_done,
                          "must carry no evidence or completion signals")
            self._require(self.submission_attempted_at is None
                          and self.submitted_at is None
                          and self.response_observed_at is None
                          and self.terminal_at is None,
                          "must carry no attempt/submit/response/terminal "
                          "timestamps")
        elif s is AdapterState.SUBMITTED:
            self._require(has_sub, "requires submission_evidence")
            self._require(not has_resp and not has_done,
                          "response/completion evidence means a later state")
            self._require(self.submission_attempted_at is not None
                          and self.submitted_at is not None,
                          "requires submission_attempted_at and submitted_at")
            self._require(self.response_observed_at is None
                          and self.terminal_at is None,
                          "must carry no response/terminal timestamps")
        elif s is AdapterState.RESPONSE_OBSERVED:
            self._require(has_sub and has_resp,
                          "requires submission and response evidence")
            self._require(not has_done,
                          "completion signals mean completed")
            self._require(self.submission_attempted_at is not None
                          and self.submitted_at is not None
                          and self.response_observed_at is not None,
                          "requires attempted/submitted/response timestamps")
            self._require(self.terminal_at is None,
                          "must carry no terminal timestamp")
        elif s is AdapterState.COMPLETED:
            self._require(has_sub and has_resp and has_done,
                          "requires submission evidence, response evidence "
                          "and at least one completion signal")
            self._require(self.submission_attempted_at is not None
                          and self.submitted_at is not None
                          and self.response_observed_at is not None
                          and self.terminal_at is not None,
                          "requires attempted/submitted/response/terminal "
                          "timestamps")
        elif s is AdapterState.FAILED:
            self._require(not has_done,
                          "must carry no completion signals")
            self._require(self.terminal_at is not None,
                          "requires terminal_at")
            self._require(not has_resp or has_sub,
                          "response evidence without submission evidence "
                          "is not credible")
            self._require(has_resp == (self.response_observed_at is not None),
                          "response evidence and response_observed_at "
                          "must agree")
            self._require(not has_sub or self.submitted_at is not None,
                          "submission evidence requires submitted_at")
            if self.error_class in _PRE_SUBMIT_ERRORS:
                self._require(not has_sub and not has_resp
                              and self.submitted_at is None
                              and self.response_observed_at is None,
                              f"pre-submit error {self.error_class.value} "
                              "must carry no submission/response evidence")
        elif s is AdapterState.SUBMISSION_UNKNOWN:
            self._require(not has_sub and not has_resp and not has_done,
                          "must carry no evidence or completion signals "
                          "(proof would make it a known state)")
            self._require(self.submission_attempted_at is not None,
                          "requires submission_attempted_at")
            self._require(self.submitted_at is None
                          and self.response_observed_at is None
                          and self.terminal_at is None,
                          "must carry no submitted/response/terminal "
                          "timestamps")

    def _validate_error_shape(self) -> None:
        s, err = self.state, self.error_class
        if s is AdapterState.FAILED:
            self._require(err is not AdapterErrorClass.NONE
                          and err is not AdapterErrorClass.SUBMISSION_UNKNOWN,
                          "requires a definitive error_class (an unknown "
                          "submission outcome is submission_unknown)")
        elif s is AdapterState.SUBMISSION_UNKNOWN:
            self._require(err is AdapterErrorClass.SUBMISSION_UNKNOWN,
                          "requires error_class submission_unknown")
        else:
            self._require(err is AdapterErrorClass.NONE,
                          "error_class must be none outside failed / "
                          "submission_unknown")
        expected = default_retryability(s, err)
        self._require(self.retryability is expected,
                      f"retryability must be {expected.value} for "
                      f"error_class {err.value}")

    def _validate_timestamp_order(self) -> None:
        chain = [
            ("submission_attempted_at", self.submission_attempted_at),
            ("submitted_at", self.submitted_at),
            ("submission_evidence.observed_at",
             self.submission_evidence.observed_at
             if self.submission_evidence else None),
            ("response_observed_at", self.response_observed_at),
            ("response_evidence.observed_at",
             self.response_evidence.observed_at
             if self.response_evidence else None),
        ]
        chain += [("terminal_at", self.terminal_at),
                  ("observed_at", self.observed_at)]
        present = [(name, value) for name, value in chain if value is not None]
        for (prev_name, prev), (name, value) in zip(present, present[1:]):
            if value < prev:
                raise ContractValidationError(
                    f"timestamps out of order: {name} is before {prev_name}")
        # Completion signals are a set, not a sequence: bound each one
        # individually, whatever order they were listed in.
        lower = self.response_evidence.observed_at \
            if self.response_evidence else None
        upper = self.terminal_at or self.observed_at
        for i, signal in enumerate(self.completion_signals):
            if lower is not None and signal.observed_at < lower:
                raise ContractValidationError(
                    f"timestamps out of order: completion_signals[{i}]"
                    ".observed_at is before response_evidence.observed_at")
            if signal.observed_at > upper:
                raise ContractValidationError(
                    f"timestamps out of order: completion_signals[{i}]"
                    ".observed_at is after terminal_at/observed_at")

    # -- serialization -----------------------------------------------------

    def to_dict(self) -> Dict[str, object]:
        """JSON-serializable audit view; contains no credential material."""
        return {
            "provider": self.provider,
            "account_key": self.account_key,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "transport_kind": self.transport_kind.value,
            "state": self.state.value,
            "observed_at": _iso(self.observed_at),
            "submission_attempted_at": _iso(self.submission_attempted_at),
            "submitted_at": _iso(self.submitted_at),
            "response_observed_at": _iso(self.response_observed_at),
            "terminal_at": _iso(self.terminal_at),
            "submission_evidence": (self.submission_evidence.to_dict()
                                    if self.submission_evidence else None),
            "response_evidence": (self.response_evidence.to_dict()
                                  if self.response_evidence else None),
            "completion_signals": [s.to_dict()
                                   for s in self.completion_signals],
            "error_class": self.error_class.value,
            "retryability": self.retryability.value,
        }

    @classmethod
    def from_dict(cls, data: object) -> "AdapterResult":
        if not isinstance(data, dict):
            raise TypeError("adapter result must be a dict")
        expected = {
            "provider", "account_key", "task_id", "run_id",
            "transport_kind", "state", "observed_at",
            "submission_attempted_at", "submitted_at",
            "response_observed_at", "terminal_at", "submission_evidence",
            "response_evidence", "completion_signals", "error_class",
            "retryability",
        }
        if set(data) != expected:
            raise ContractValidationError(
                "adapter result must have exactly the contract fields; "
                f"missing={sorted(expected - set(data))} "
                f"extra={sorted(set(data) - expected)}")
        signals = data["completion_signals"]
        if not isinstance(signals, list):
            raise TypeError("completion_signals must be a list")

        def opt_ts(name):
            value = data[name]
            return None if value is None else _parse_ts(name, value)

        def opt_evidence(name):
            value = data[name]
            return None if value is None else Evidence.from_dict(value)

        return cls(
            provider=data["provider"],
            account_key=data["account_key"],
            task_id=data["task_id"],
            run_id=data["run_id"],
            transport_kind=_parse_enum(
                TransportKind, "transport_kind", data["transport_kind"]),
            state=_parse_enum(AdapterState, "state", data["state"]),
            observed_at=_parse_ts("observed_at", data["observed_at"]),
            submission_attempted_at=opt_ts("submission_attempted_at"),
            submitted_at=opt_ts("submitted_at"),
            response_observed_at=opt_ts("response_observed_at"),
            terminal_at=opt_ts("terminal_at"),
            submission_evidence=opt_evidence("submission_evidence"),
            response_evidence=opt_evidence("response_evidence"),
            completion_signals=tuple(
                Evidence.from_dict(s) for s in signals),
            error_class=_parse_enum(
                AdapterErrorClass, "error_class", data["error_class"]),
            retryability=_parse_enum(
                Retryability, "retryability", data["retryability"]),
        )


def validate_transition(previous: AdapterResult,
                        current: AdapterResult) -> AdapterResult:
    """Validate ``previous -> current`` for one run; return ``current``.

    Rejects illegal state edges (including any move out of a terminal
    state and ``submission_unknown -> submitted``), identity/transport
    changes, rewritten evidence or timestamps, and a backwards
    ``observed_at``.
    """
    if not isinstance(previous, AdapterResult) \
            or not isinstance(current, AdapterResult):
        raise TypeError("previous/current must be AdapterResult values")
    for name in ("provider", "account_key", "task_id", "run_id",
                 "transport_kind"):
        if getattr(previous, name) != getattr(current, name):
            raise InvalidTransitionError(
                f"{name} changed within a run; a different {name} is a "
                "different run")
    if not can_transition(previous.state, current.state):
        raise InvalidTransitionError(
            f"illegal transition {previous.state.value} -> "
            f"{current.state.value}")
    if current.observed_at < previous.observed_at:
        raise InvalidTransitionError(
            "observed_at moved backwards within a run")
    for name in ("submission_attempted_at", "submitted_at",
                 "response_observed_at", "submission_evidence",
                 "response_evidence"):
        before = getattr(previous, name)
        if before is not None and getattr(current, name) != before:
            raise InvalidTransitionError(
                f"{name} was rewritten within a run")
    return current


class TransportAdapter(Protocol):
    """Structural interface every transport adapter implements."""

    provider: str
    account_key: str
    transport_kind: TransportKind

    def submit(self, task_id: str, run_id: str) -> AdapterResult:
        """Attempt submission once; never resend an attempted run."""
        ...

    def poll(self, task_id: str, run_id: str) -> AdapterResult:
        """Return the latest snapshot without side effects."""
        ...


# --- Mock adapter (offline example / test double) -----------------------------

_MOCK_EVIDENCE = {
    TransportKind.OFFICIAL_API: (
        EvidenceKind.API_ACK, EvidenceKind.API_RESPONSE,
        EvidenceKind.API_TERMINAL),
    TransportKind.VISIBLE_UI: (
        EvidenceKind.UI_CONFIRMED, EvidenceKind.UI_RESPONSE,
        EvidenceKind.UI_COMPLETION),
    TransportKind.CLI: (
        EvidenceKind.CLI_ACCEPTED, EvidenceKind.CLI_OUTPUT,
        EvidenceKind.CLI_EXIT),
}


class MockTransportAdapter:
    """Deterministic offline adapter; touches no account or network.

    ``outcome`` scripts the run's fate: ``completed`` walks
    submitted -> response_observed -> completed across polls;
    ``failed`` fails definitively at submit time with ``error_class``;
    ``submission_unknown`` loses the submission proof at submit time.
    Re-``submit`` of an attempted run returns the current snapshot and
    never counts a second attempt -- the no-resend rule in action.
    Timestamps come from a deterministic ticking clock seeded at
    ``base_time`` so tests need no wall clock.
    """

    def __init__(self, *, provider: str = "mock-provider",
                 account_key: str = "mock-worker-1",
                 transport_kind: TransportKind = TransportKind.OFFICIAL_API,
                 outcome: AdapterState = AdapterState.COMPLETED,
                 error_class: AdapterErrorClass = AdapterErrorClass.TRANSIENT,
                 base_time: Optional[datetime] = None) -> None:
        _validate_identity("provider", provider)
        _validate_identity("account_key", account_key)
        if not isinstance(transport_kind, TransportKind):
            raise TypeError("transport_kind must be a TransportKind")
        if outcome not in (AdapterState.COMPLETED, AdapterState.FAILED,
                           AdapterState.SUBMISSION_UNKNOWN):
            raise ContractValidationError(
                "mock outcome must be completed, failed or "
                "submission_unknown")
        if not isinstance(error_class, AdapterErrorClass):
            raise TypeError("error_class must be an AdapterErrorClass")
        if outcome is AdapterState.FAILED and error_class in (
                AdapterErrorClass.NONE, AdapterErrorClass.SUBMISSION_UNKNOWN):
            raise ContractValidationError(
                "mock failed outcome needs a definitive error_class")
        self.provider = provider
        self.account_key = account_key
        self.transport_kind = transport_kind
        self._outcome = outcome
        self._error_class = error_class
        self._base_time = _validate_aware(
            "base_time", base_time or datetime(2026, 12, 11, tzinfo=timezone.utc))
        self._tick = 0
        self._lock = threading.Lock()
        self._runs: Dict[Tuple[str, str], AdapterResult] = {}
        self.submission_attempts = 0

    def _now(self) -> datetime:
        self._tick += 1
        return self._base_time + timedelta(seconds=self._tick)

    def _snapshot(self, task_id: str, run_id: str, **kw) -> AdapterResult:
        return AdapterResult(
            provider=self.provider, account_key=self.account_key,
            task_id=task_id, run_id=run_id,
            transport_kind=self.transport_kind, **kw)

    def submit(self, task_id: str, run_id: str) -> AdapterResult:
        _validate_identity("task_id", task_id)
        _validate_identity("run_id", run_id)
        with self._lock:
            existing = self._runs.get((task_id, run_id))
            if existing is not None:
                return existing  # already attempted: never resend
            self.submission_attempts += 1
            attempted = self._now()
            if self._outcome is AdapterState.SUBMISSION_UNKNOWN:
                result = self._snapshot(
                    task_id, run_id, state=AdapterState.SUBMISSION_UNKNOWN,
                    observed_at=self._now(),
                    submission_attempted_at=attempted,
                    error_class=AdapterErrorClass.SUBMISSION_UNKNOWN,
                    retryability=Retryability.MANUAL_RECONCILE)
            elif self._outcome is AdapterState.FAILED:
                terminal = self._now()
                result = self._snapshot(
                    task_id, run_id, state=AdapterState.FAILED,
                    observed_at=self._now(),
                    submission_attempted_at=attempted,
                    terminal_at=terminal,
                    error_class=self._error_class,
                    retryability=default_retryability(
                        AdapterState.FAILED, self._error_class))
            else:
                submitted = self._now()
                kind = _MOCK_EVIDENCE[self.transport_kind][0]
                result = self._snapshot(
                    task_id, run_id, state=AdapterState.SUBMITTED,
                    observed_at=self._now(),
                    submission_attempted_at=attempted,
                    submitted_at=submitted,
                    submission_evidence=Evidence(
                        kind=kind, observed_at=submitted,
                        detail="mock submission accepted",
                        reference=f"mock-sub-{run_id}"))
            self._runs[(task_id, run_id)] = result
            return result

    def poll(self, task_id: str, run_id: str) -> AdapterResult:
        _validate_identity("task_id", task_id)
        _validate_identity("run_id", run_id)
        with self._lock:
            current = self._runs.get((task_id, run_id))
            if current is None:
                raise KeyError(f"unknown mock run {task_id}/{run_id}")
            if current.state is AdapterState.SUBMITTED:
                response_at = self._now()
                kind = _MOCK_EVIDENCE[self.transport_kind][1]
                nxt = self._snapshot(
                    task_id, run_id, state=AdapterState.RESPONSE_OBSERVED,
                    observed_at=self._now(),
                    submission_attempted_at=current.submission_attempted_at,
                    submitted_at=current.submitted_at,
                    response_observed_at=response_at,
                    submission_evidence=current.submission_evidence,
                    response_evidence=Evidence(
                        kind=kind, observed_at=response_at,
                        detail="mock response observed",
                        reference=f"mock-resp-{run_id}"))
            elif current.state is AdapterState.RESPONSE_OBSERVED:
                signal_at = self._now()
                kind = _MOCK_EVIDENCE[self.transport_kind][2]
                nxt = self._snapshot(
                    task_id, run_id, state=AdapterState.COMPLETED,
                    observed_at=self._now(),
                    submission_attempted_at=current.submission_attempted_at,
                    submitted_at=current.submitted_at,
                    response_observed_at=current.response_observed_at,
                    terminal_at=signal_at,
                    submission_evidence=current.submission_evidence,
                    response_evidence=current.response_evidence,
                    completion_signals=(Evidence(
                        kind=kind, observed_at=signal_at,
                        detail="mock completion signal",
                        reference=f"mock-done-{run_id}"),))
            else:
                return current  # terminal or unknown: poll is side-effect free
            validate_transition(current, nxt)
            self._runs[(task_id, run_id)] = nxt
            return nxt
