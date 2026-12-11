#!/usr/bin/env python3
"""AMOS Stage1 offline integration (lane A): P1 + P2 composition.

Composes ONLY the existing public interfaces of the delivery-repo
orchestration modules (Mock/offline, all previously PASS):

* ``context_fingerprint`` -- ``ContextDeduper.deliver`` / ``fingerprint``
  / ``render_prompt`` (P1-A fingerprint dedup),
* ``quota_selector`` -- ``QuotaSelector.select_and_reserve`` /
  ``record_outcome`` (P1-B quota/cooldown-aware selection),
* ``bounded`` -- ``BoundedOrchestrator.parallel`` / ``review`` (P2-A),
* ``adapter_contract`` -- ``MockTransportAdapter`` submit/poll plus
  ``validate_transition`` / ``is_terminal`` (P2-B).

No module internals are touched, nothing here opens a socket, reads a
credential, or contacts a real account/provider.  The default adapter
factory builds a deterministic ``MockTransportAdapter`` per member;
callers may inject another deterministic fake factory with the same
public shape (``provider`` / ``account_key`` / ``submit`` / ``poll``).

Per-member execution order inside the bounded member callable:

1. fail-closed gates (cancel token / overall deadline / request expiry)
   -- checked again immediately before the provider call, so a member
   whose slot was terminalised by deadline/cancel while queued never
   reaches quota, context delivery, or the provider at all (the bounded
   orchestrator never invokes its callable), and a member that starts
   but crosses the deadline before submitting still does not submit;
2. quota ``select_and_reserve`` (no eligible account -> no context
   delivery, no provider call);
3. context ``deliver`` (reference decisions send nothing; a changed
   fingerprint sends only the incremental payload);
4. adapter ``submit`` once, then ``poll`` until a terminal state,
   validating every transition and the provider/account/task/run
   identity of every snapshot;
5. quota ``record_outcome`` exactly once per reservation;
6. the deterministic responder produces the member output / draft /
   reviewer opinion (reviewer output is passed through untouched so
   the bounded review layer binds identity and discards malformed or
   forged opinions).

Fail-closed rules specific to this composition layer:

* Malformed plans/snapshots/bundles are rejected for the WHOLE run in
  preflight, before any quota reservation, context delivery, or
  provider call (atomic: one bad member poisons the run, nobody runs).
* An expired request (``now >= expires_at``) is rejected before any
  side effect; replaying the same idempotency key stays rejected.
* Duplicate submission of the same idempotency key + identical payload
  returns the cached result with zero new side effects; the same key
  with a different payload, a reused ``task_id`` with a changed task
  identity, or an out-of-sequence ``attempt`` is a conflict.
* A whole-run retry (``attempt`` = previous + 1) never resubmits a
  member that already completed: its cached output is replayed (only
  if its context fingerprint is unchanged), while retryable members
  re-select (a different account, per the quota selector) and get a
  reference/incremental context decision.  Members in
  ``submission_unknown`` / terminal / still-running state fail closed.
* Adapter failures only map to a retryable quota outcome when the
  error class is definitively pre-submit (rate-limit / quota /
  auth / forbidden / invalid-request / pre-submit network/timeout).
  Anything else after an attempted submission (transient, provider
  unavailable, unknown, malformed snapshot, identity mismatch, poll
  failure, non-terminal after ``max_polls``) records
  ``submission_unknown`` in the quota selector: no account switch, no
  resend, serial mutex retained until human reconciliation.
* Context delivery that may have landed (``DeliveryUnknownError``)
  likewise records ``submission_unknown`` and never calls the provider;
  definite non-delivery (``SendNotDeliveredError``) is retryable
  pre-submit.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple


# S1-R1/R2-R1: immutable dependency provenance, verified BEFORE any
# orchestration module is imported/executed.  Updating a dependency
# requires updating this pin in the same delivery that re-reviews it.
DEPENDENCY_REPO = "yspeng0366/amos-review-deliveries"
DEPENDENCY_COMMIT = "7516162b8c097b0b5239955ec8e1eb3aaf93d4e8"
DEPENDENCY_SHA256 = {
    "orchestration/__init__.py":
        "b7d9868acf717569168fcf8972492bb352875a7f4cebd3f87281965f5babdc7d",
    "orchestration/adapter_contract.py":
        "fbdbc64a23435ab12b76188fa72362f42f412992cab19bb5c9872c37e3a6726a",
    "orchestration/bounded.py":
        "7695bc3e66d11c1d83ae44ca5d2336f844d3d2f4c4829a38d556319e64f3157b",
    "orchestration/context_fingerprint.py":
        "770d74792eecdc42aaaed162faf633abc75220a7ce48df618be63408351d1c0a",
    "orchestration/quota_selector.py":
        "07b0ba49971471b2199b1753df27f28ec4a18029300b14f02c7a5b7d58b38ab0",
}


def verify_dependency_pins(root):
    """Verify pinned files at ``root``; raise ImportError on mismatch.

    Pure file hashing: imports nothing from the candidate checkout."""
    root = Path(root)
    for rel, expected in sorted(DEPENDENCY_SHA256.items()):
        path = root / rel
        if not path.is_file():
            raise ImportError(f"pinned dependency missing: {rel} under {root}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ImportError(
                f"pinned dependency mismatch: {rel} sha256={actual} "
                f"expected {expected} (commit {DEPENDENCY_COMMIT}); "
                "refusing unexpected import path/revision")
    return root


def _bootstrap_orchestration():
    """Resolve + pin-verify the orchestration checkout, THEN importable.

    No orchestration module code executes before verification: candidate
    roots are located by file existence only, hashes verified, and the
    verified root is placed first on sys.path so imports load from it.
    If orchestration was already imported by the caller, its root must
    still match the pins or import of this module fails closed."""
    loaded = sys.modules.get("orchestration")
    if loaded is not None:
        # S1-R4-R1: reject every un-attested preloaded package.  The only
        # accepted preload carries a pre-import attestation (see
        # stage1_attestation.attest / repo-root conftest) bound to the
        # exact root and pinned hashes, created before package execution.
        # A post-import disk hash alone is never treated as trust.
        att = sys.modules.get("amos_stage1_attestation")
        if att is None or getattr(att, "sha256", None) != DEPENDENCY_SHA256 \
                or getattr(att, "commit", None) != DEPENDENCY_COMMIT:
            raise ImportError(
                "un-attested preloaded orchestration package rejected; "
                "import stage1_integration first, or call "
                "stage1_attestation.attest(root) before importing "
                "orchestration")
        if not getattr(loaded, "__file__", None):
            raise ImportError(
                "preloaded orchestration has no file provenance; refusing")
        root = Path(loaded.__file__).resolve().parent.parent
        if str(root) != getattr(att, "root", None):
            raise ImportError(
                "preloaded orchestration root != attested root; refusing")
        for name, mod in list(sys.modules.items()):
            if name.startswith("orchestration.") and getattr(
                    mod, "__file__", None):
                if root not in Path(mod.__file__).resolve().parents:
                    raise ImportError(
                        f"preloaded submodule {name} outside attested root")
        return root
    candidates = []
    env = os.environ.get("AMOS_ORCHESTRATION_PARENT")
    if env:
        candidates.append(Path(env))
    here = Path(__file__).resolve()
    candidates.append(here.parent.parent)
    for parent in here.parents:
        candidates.append(parent / "amos-review-deliveries")
        candidates.append(parent)
    for entry in sys.path:
        if entry:
            candidates.append(Path(entry))
    candidates.append(Path.home() / "workspace" / "amos-review-deliveries")
    seen = set()
    for cand in candidates:
        try:
            cand = cand.resolve()
        except OSError:
            continue
        if cand in seen:
            continue
        seen.add(cand)
        if (cand / "orchestration" / "bounded.py").is_file():
            verify_dependency_pins(cand)  # raises before any import
            if str(cand) in sys.path:
                sys.path.remove(str(cand))
            sys.path.insert(0, str(cand))
            return cand
    raise ImportError(
        "cannot locate delivery-repo orchestration package; set "
        "AMOS_ORCHESTRATION_PARENT to its parent directory")


DEPENDENCY_ROOT = _bootstrap_orchestration()
import orchestration as _orchestration_pkg  # noqa: E402
_orchestration_pkg._amos_stage1_pin_verified_root = str(DEPENDENCY_ROOT)

from orchestration.adapter_contract import (  # noqa: E402
    AdapterErrorClass,
    AdapterResult,
    AdapterState,
    MockTransportAdapter,
    TransportKind,
    is_terminal,
    validate_transition,
)
from orchestration.bounded import (  # noqa: E402
    BoundedOrchestrator,
    BoundedResult,
    CancelToken,
    MemberOutcome,
    MemberRequest,
    MemberSpec,
    MemberStatus,
    ReviewResult,
    RunStatus,
    TaskContract,
    snapshot_fingerprint,
)
from orchestration.context_fingerprint import (  # noqa: E402
    ContextDeduper,
    Decision,
    DeliveryUnknownError,
    SendNotDeliveredError,
    fingerprint as context_fingerprint,
    render_prompt,
)
from orchestration.quota_selector import (  # noqa: E402
    ErrorClass,
    QuotaSelector,
    SelectionResult,
)

__all__ = [
    "DeterministicFakeAdapter",
    "MemberPlan",
    "MemberRunRecord",
    "Stage1ConflictError",
    "Stage1Error",
    "Stage1ExpiredError",
    "Stage1Integration",
    "Stage1MemberError",
    "Stage1Result",
    "Stage1ValidationError",
]

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$")

# Adapter error classes that definitively happened before any submission
# was accepted (mirrors the adapter contract's pre-submit family).  Only
# these may become a retryable quota outcome; everything else fails
# closed as submission_unknown.
_PRE_SUBMIT_ADAPTER_ERRORS = frozenset({
    AdapterErrorClass.RATE_LIMITED,
    AdapterErrorClass.QUOTA_EXHAUSTED,
    AdapterErrorClass.AUTH_FAILED,
    AdapterErrorClass.FORBIDDEN,
    AdapterErrorClass.NETWORK_PRE_SUBMIT,
    AdapterErrorClass.TIMEOUT_PRE_SUBMIT,
    AdapterErrorClass.INVALID_REQUEST,
})


class Stage1Error(Exception):
    """Base class for Stage1 integration errors."""


class Stage1ValidationError(Stage1Error, ValueError):
    """Malformed request/plan; rejected in preflight, zero side effects."""


class Stage1ConflictError(Stage1Error):
    """Idempotency-key / task-identity / attempt-sequence conflict."""


class Stage1ExpiredError(Stage1Error):
    """Request expired before execution; rejected, zero side effects."""


class Stage1MemberError(Stage1Error):
    """One member failed; raised into the bounded layer for isolation."""


@dataclass(frozen=True)
class MemberPlan:
    """One logical member: identity + context bundle + quota demand.

    ``output`` is the deterministic value returned on transport success
    (parallel output / author draft / reviewer opinion mapping) unless
    ``responder(request, adapter_result)`` is given.  Reviewer output
    is handed to the bounded review layer untouched: identity binding
    and malformed-opinion discarding are its job, not preflight's.
    """

    member_id: str
    session_id: str
    bundle: Mapping[str, Any]
    quota_unit: Optional[str] = "requests"
    cost: float = 1.0
    provider: Optional[str] = None
    pinned_account_id: Optional[str] = None
    pinned_provider: Optional[str] = None
    output: Any = None
    responder: Optional[Callable[[MemberRequest, AdapterResult], Any]] = None
    adapter_outcome: AdapterState = AdapterState.COMPLETED
    adapter_error_class: AdapterErrorClass = AdapterErrorClass.TRANSIENT
    transport_kind: TransportKind = TransportKind.OFFICIAL_API
    retry_after_s: Optional[float] = None


@dataclass(frozen=True)
class MemberRunRecord:
    """Auditable per-member composition record (no context content)."""

    member_id: str
    session_id: str
    status: str  # succeeded|already_completed|failed|no_quota|
    #              submission_unknown|cancelled|timed_out|skipped|
    #              already_started|not_started
    provider: Optional[str] = None
    account_id: Optional[str] = None
    context_action: Optional[str] = None  # full|incremental|reference|...
    context_fingerprint: Optional[str] = None
    changed_sections: Tuple[str, ...] = ()
    context_idempotency_key: Optional[str] = None
    adapter_states: Tuple[str, ...] = ()
    submit_calls: int = 0
    poll_calls: int = 0
    quota_outcome: Optional[str] = None  # ErrorClass value recorded
    selection_reasons: Tuple[str, ...] = ()
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "member_id": self.member_id,
            "session_id": self.session_id,
            "status": self.status,
            "provider": self.provider,
            "account_id": self.account_id,
            "context_action": self.context_action,
            "context_fingerprint": self.context_fingerprint,
            "changed_sections": list(self.changed_sections),
            "context_idempotency_key": self.context_idempotency_key,
            "adapter_states": list(self.adapter_states),
            "submit_calls": self.submit_calls,
            "poll_calls": self.poll_calls,
            "quota_outcome": self.quota_outcome,
            "selection_reasons": list(self.selection_reasons),
            "error": self.error,
        }


@dataclass(frozen=True)
class Stage1Result:
    mode: str  # parallel | review
    task_id: str
    run_id: str
    attempt: int
    idempotency_key: str
    request_fingerprint: str
    status: RunStatus
    bounded: BoundedResult
    records: Tuple[MemberRunRecord, ...] = ()

    @property
    def succeeded(self) -> bool:
        return self.status is RunStatus.SUCCEEDED

    def record_for(self, member_id: str) -> MemberRunRecord:
        for record in self.records:
            if record.member_id == member_id:
                return record
        raise KeyError(member_id)

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "mode": self.mode,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "attempt": self.attempt,
            "idempotency_key": self.idempotency_key,
            "request_fingerprint": self.request_fingerprint,
            "status": self.status.value,
            "reason": self.bounded.reason,
            "returned_to_control": self.bounded.returned_to_control,
            "records": [r.to_dict() for r in self.records],
            "outcomes": [
                {
                    "member_id": o.member_id,
                    "session_id": o.session_id,
                    "phase": o.phase,
                    "status": o.status.value,
                    "error": o.error,
                }
                for o in self.bounded.outcomes
            ],
        }
        if isinstance(self.bounded, ReviewResult):
            data["opinions"] = [o.to_dict() for o in self.bounded.opinions]
            data["violations"] = list(self.bounded.violations)
            data["final_verdict"] = (
                self.bounded.final_verdict.to_dict()
                if self.bounded.final_verdict else None)
        return data


class DeterministicFakeAdapter:
    """Counting wrapper around ``MockTransportAdapter`` (offline)."""

    def __init__(self, *, provider: str, account_key: str, plan: MemberPlan,
                 base_time: datetime) -> None:
        self._inner = MockTransportAdapter(
            provider=provider, account_key=account_key,
            transport_kind=plan.transport_kind,
            outcome=plan.adapter_outcome,
            error_class=plan.adapter_error_class,
            base_time=base_time)
        self.provider = provider
        self.account_key = account_key
        self.transport_kind = plan.transport_kind
        self.submit_calls = 0
        self.poll_calls = 0

    @property
    def submission_attempts(self) -> int:
        return self._inner.submission_attempts

    def submit(self, task_id: str, run_id: str) -> AdapterResult:
        self.submit_calls += 1
        return self._inner.submit(task_id, run_id)

    def poll(self, task_id: str, run_id: str) -> AdapterResult:
        self.poll_calls += 1
        return self._inner.poll(task_id, run_id)


def _default_adapter_factory(plan: MemberPlan, provider: str,
                             account_id: str,
                             now: datetime) -> DeterministicFakeAdapter:
    return DeterministicFakeAdapter(
        provider=provider, account_key=account_id, plan=plan, base_time=now)


def _default_summarizer(request: Any) -> Dict[str, str]:
    recommendations = [o.recommendation for o in request.opinions]
    if recommendations and all(r == "approve" for r in recommendations):
        return {"verdict": "approve",
                "rationale": "all usable reviewer opinions approve"}
    return {"verdict": "revise",
            "rationale": "at least one usable reviewer opinion "
                         "does not approve"}


def _aware(name: str, value: Any) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None \
            or value.utcoffset() is None:
        raise Stage1ValidationError(f"{name} must be timezone-aware")
    return value


def _check_timeout(name: str, value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0:
        raise Stage1ValidationError(f"{name} must be a positive number or None")
    return float(value)


def _callable_name(fn: Any) -> str:
    if fn is None:
        return ""
    return f"{getattr(fn, '__module__', type(fn).__name__)}." \
           f"{getattr(fn, '__qualname__', type(fn).__name__)}"


class Stage1Integration:
    """Compose dedup + quota selection + bounded parallel/review.

    One instance owns the idempotency registry and completed-member
    output cache; the deduper ledger and quota selector still prevent
    resubmission across instances, but cached outputs are per-instance
    (a foreign completed member fails closed instead of inventing an
    output).  Runs on one instance are serialised; do not re-enter the
    same instance from a responder/summarizer.
    """

    def __init__(self, *, deduper: ContextDeduper,
                 quota_selector: QuotaSelector,
                 orchestrator: Optional[BoundedOrchestrator] = None,
                 adapter_factory: Optional[Callable[..., Any]] = None,
                 context_sender: Optional[Callable[[Decision, str], Any]] = None,
                 clock: Optional[Callable[[], datetime]] = None,
                 max_polls: int = 8) -> None:
        if isinstance(max_polls, bool) or not isinstance(max_polls, int) \
                or max_polls < 1:
            raise Stage1ValidationError("max_polls must be an integer >= 1")
        self._deduper = deduper
        self._quota = quota_selector
        self._orchestrator = orchestrator or BoundedOrchestrator()
        self._adapter_factory = adapter_factory or _default_adapter_factory
        self._context_sender = context_sender
        self._clock = clock
        self._max_polls = max_polls
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        # idempotency_key -> (request_fingerprint, result | expired marker)
        self._by_key: Dict[str, Tuple[str, Optional[Stage1Result]]] = {}
        # task_id -> (task_identity_fingerprint, last_attempt)
        self._tasks: Dict[str, Tuple[str, int]] = {}
        # (task_id, member_id) -> (bundle_fp, output, provider, account)
        self._completed: Dict[Tuple[str, str],
                              Tuple[str, Any, str, str]] = {}
        self._adapter_events: List[Dict[str, Any]] = []
        self._delivered_contexts: List[Dict[str, Any]] = []

    # -- introspection (metadata only; never context content) ---------------

    @property
    def adapter_events(self) -> Tuple[Dict[str, Any], ...]:
        """Factory/submit/poll events, in order, for late-call proofs."""
        with self._state_lock:
            return tuple(dict(e) for e in self._adapter_events)

    @property
    def delivered_contexts(self) -> Tuple[Dict[str, Any], ...]:
        with self._state_lock:
            return tuple(dict(e) for e in self._delivered_contexts)

    # -- public modes ---------------------------------------------------------

    def run_parallel(self, *, task_id: str, members: Sequence[MemberPlan],
                     input_snapshot: Any, input_version: Any = "1",
                     attempt: int = 1,
                     idempotency_key: Optional[str] = None,
                     expires_at: Optional[datetime] = None,
                     now: Optional[datetime] = None,
                     cancel_token: Optional[CancelToken] = None,
                     member_timeout_s: Optional[float] = None,
                     overall_timeout_s: Optional[float] = None,
                     ) -> Stage1Result:
        plans = self._preflight(
            mode="parallel", task_id=task_id, plans=list(members or []),
            input_snapshot=input_snapshot, input_version=input_version,
            attempt=attempt, expires_at=expires_at, now=now,
            cancel_token=cancel_token, member_timeout_s=member_timeout_s,
            overall_timeout_s=overall_timeout_s)
        return self._run(
            mode="parallel", task_id=task_id, plans=plans,
            input_snapshot=input_snapshot, input_version=input_version,
            attempt=attempt, idempotency_key=idempotency_key,
            expires_at=expires_at, now=now, cancel_token=cancel_token,
            member_timeout_s=member_timeout_s,
            overall_timeout_s=overall_timeout_s,
            contract=None, summarizer=None, summarizer_id="control_plane")

    def run_review(self, *, task_id: str, author: MemberPlan,
                   reviewers: Sequence[MemberPlan],
                   contract: TaskContract, input_snapshot: Any,
                   input_version: Any = "1", attempt: int = 1,
                   idempotency_key: Optional[str] = None,
                   expires_at: Optional[datetime] = None,
                   now: Optional[datetime] = None,
                   cancel_token: Optional[CancelToken] = None,
                   member_timeout_s: Optional[float] = None,
                   overall_timeout_s: Optional[float] = None,
                   summarizer: Optional[Callable[[Any], Any]] = None,
                   summarizer_id: str = "control_plane",
                   ) -> Stage1Result:
        if not isinstance(contract, TaskContract):
            raise Stage1ValidationError("contract must be a TaskContract")
        if summarizer is not None and not callable(summarizer):
            raise Stage1ValidationError("summarizer must be callable")
        plans = self._preflight(
            mode="review", task_id=task_id,
            plans=[author] + list(reviewers or []),
            input_snapshot=input_snapshot, input_version=input_version,
            attempt=attempt, expires_at=expires_at, now=now,
            cancel_token=cancel_token, member_timeout_s=member_timeout_s,
            overall_timeout_s=overall_timeout_s)
        return self._run(
            mode="review", task_id=task_id, plans=plans,
            input_snapshot=input_snapshot, input_version=input_version,
            attempt=attempt, idempotency_key=idempotency_key,
            expires_at=expires_at, now=now, cancel_token=cancel_token,
            member_timeout_s=member_timeout_s,
            overall_timeout_s=overall_timeout_s,
            contract=contract,
            summarizer=summarizer or _default_summarizer,
            summarizer_id=summarizer_id)

    # -- preflight (atomic: any failure -> zero side effects) -----------------

    def _preflight(self, *, mode: str, task_id: Any, plans: List[Any],
                   input_snapshot: Any, input_version: Any, attempt: Any,
                   expires_at: Any, now: Any, cancel_token: Any,
                   member_timeout_s: Any, overall_timeout_s: Any,
                   ) -> List[MemberPlan]:
        if not isinstance(task_id, str) or not _ID_RE.match(task_id):
            raise Stage1ValidationError(
                "task_id must be a 1..128 char identity label")
        if isinstance(attempt, bool) or not isinstance(attempt, int) \
                or attempt < 1:
            raise Stage1ValidationError("attempt must be an integer >= 1")
        if expires_at is not None:
            _aware("expires_at", expires_at)
        if now is not None:
            _aware("now", now)
        if cancel_token is not None and not isinstance(cancel_token,
                                                       CancelToken):
            raise Stage1ValidationError("cancel_token must be a CancelToken")
        _check_timeout("member_timeout_s", member_timeout_s)
        _check_timeout("overall_timeout_s", overall_timeout_s)
        if not isinstance(input_version, (str, int)) \
                or isinstance(input_version, bool) \
                or str(input_version) == "":
            raise Stage1ValidationError(
                "input_version must be a non-empty str/int")
        try:
            snapshot_fingerprint(input_snapshot)
        except (ValueError, TypeError) as exc:
            raise Stage1ValidationError(
                f"malformed input_snapshot: {exc}") from exc
        if not plans:
            raise Stage1ValidationError("members must not be empty")
        seen = set()
        for plan in plans:
            if not isinstance(plan, MemberPlan):
                raise Stage1ValidationError(
                    "members must contain only MemberPlan")
            for name in ("member_id", "session_id"):
                value = getattr(plan, name)
                if not isinstance(value, str) or not _ID_RE.match(value):
                    raise Stage1ValidationError(
                        f"{name} must be a 1..128 char identity label")
            if plan.member_id in seen:
                raise Stage1ValidationError(
                    f"duplicate member_id {plan.member_id!r}")
            seen.add(plan.member_id)
            # Adapter run_id is "<run>-<member>"; keep it inside the
            # adapter identity bound.
            if len(plan.member_id) > 64:
                raise Stage1ValidationError("member_id too long (max 64)")
            try:
                context_fingerprint(plan.bundle)
            except (ValueError, TypeError) as exc:
                raise Stage1ValidationError(
                    f"malformed context bundle for {plan.member_id!r}: "
                    f"{exc}") from exc
            if plan.quota_unit is not None and (
                    not isinstance(plan.quota_unit, str)
                    or not plan.quota_unit.strip()):
                raise Stage1ValidationError(
                    "quota_unit must be a non-empty string or None")
            if isinstance(plan.cost, bool) \
                    or not isinstance(plan.cost, (int, float)) \
                    or not math.isfinite(plan.cost) or plan.cost <= 0:
                raise Stage1ValidationError("cost must be finite and > 0")
            for name in ("provider", "pinned_account_id", "pinned_provider"):
                value = getattr(plan, name)
                if value is not None and (not isinstance(value, str)
                                          or not value.strip()):
                    raise Stage1ValidationError(
                        f"{name} must be a non-empty string or None")
            if plan.responder is not None and not callable(plan.responder):
                raise Stage1ValidationError("responder must be callable")
            if plan.responder is None and plan.output is not None:
                try:
                    snapshot_fingerprint(plan.output)
                except (ValueError, TypeError) as exc:
                    raise Stage1ValidationError(
                        f"malformed output for {plan.member_id!r}: "
                        f"{exc}") from exc
            if not isinstance(plan.adapter_outcome, AdapterState) or \
                    plan.adapter_outcome not in (
                        AdapterState.COMPLETED, AdapterState.FAILED,
                        AdapterState.SUBMISSION_UNKNOWN):
                raise Stage1ValidationError(
                    "adapter_outcome must be completed/failed/"
                    "submission_unknown")
            if not isinstance(plan.adapter_error_class, AdapterErrorClass):
                raise Stage1ValidationError(
                    "adapter_error_class must be an AdapterErrorClass")
            if plan.adapter_outcome is AdapterState.FAILED and \
                    plan.adapter_error_class in (
                        AdapterErrorClass.NONE,
                        AdapterErrorClass.SUBMISSION_UNKNOWN):
                raise Stage1ValidationError(
                    "failed adapter outcome needs a definitive error_class")
            if not isinstance(plan.transport_kind, TransportKind):
                raise Stage1ValidationError(
                    "transport_kind must be a TransportKind")
            if plan.retry_after_s is not None and (
                    isinstance(plan.retry_after_s, bool)
                    or not isinstance(plan.retry_after_s, (int, float))
                    or not math.isfinite(plan.retry_after_s)
                    or plan.retry_after_s < 0):
                raise Stage1ValidationError(
                    "retry_after_s must be finite and >= 0")
        if mode == "review" and len(plans) < 2:
            raise Stage1ValidationError(
                "review needs an author and at least one reviewer")
        return plans

    # -- request identity ------------------------------------------------------

    def _plan_signature(self, plan: MemberPlan, *, full: bool) -> Dict[str, Any]:
        sig: Dict[str, Any] = {
            "member_id": plan.member_id,
            "session_id": plan.session_id,
            "quota_unit": plan.quota_unit,
            "cost": plan.cost,
            "provider": plan.provider,
            "pinned_account_id": plan.pinned_account_id,
            "pinned_provider": plan.pinned_provider,
        }
        if full:
            sig.update({
                "bundle_fingerprint": context_fingerprint(plan.bundle),
                "output_fingerprint": (
                    snapshot_fingerprint(plan.output)
                    if plan.output is not None else None),
                "responder": _callable_name(plan.responder),
                "adapter_outcome": plan.adapter_outcome.value,
                "adapter_error_class": plan.adapter_error_class.value,
                "transport_kind": plan.transport_kind.value,
                "retry_after_s": plan.retry_after_s,
            })
        return sig

    def _fingerprints(self, *, mode: str, task_id: str,
                      plans: List[MemberPlan], input_snapshot: Any,
                      input_version: Any, attempt: int,
                      expires_at: Optional[datetime],
                      member_timeout_s: Optional[float],
                      overall_timeout_s: Optional[float],
                      contract: Optional[TaskContract],
                      summarizer: Optional[Callable[..., Any]],
                      ) -> Tuple[str, str]:
        base = {
            "mode": mode,
            "task_id": task_id,
            "input_fingerprint": snapshot_fingerprint(input_snapshot),
            "input_version": str(input_version),
            "contract_fingerprint": contract.fingerprint if contract else None,
        }
        identity = dict(base, plans=[
            self._plan_signature(p, full=False) for p in plans])
        request = dict(base, attempt=attempt, plans=[
            self._plan_signature(p, full=True) for p in plans],
            expires_at=expires_at.astimezone(timezone.utc).isoformat()
            if expires_at else None,
            member_timeout_s=member_timeout_s,
            overall_timeout_s=overall_timeout_s,
            summarizer=_callable_name(summarizer))
        return (snapshot_fingerprint(identity),
                snapshot_fingerprint(request))

    # -- run -------------------------------------------------------------------

    def _run(self, *, mode: str, task_id: str, plans: List[MemberPlan],
             input_snapshot: Any, input_version: Any, attempt: int,
             idempotency_key: Optional[str],
             expires_at: Optional[datetime], now: Optional[datetime],
             cancel_token: Optional[CancelToken],
             member_timeout_s: Optional[float],
             overall_timeout_s: Optional[float],
             contract: Optional[TaskContract],
             summarizer: Optional[Callable[[Any], Any]],
             summarizer_id: str) -> Stage1Result:
        now_snapshot = now or (self._clock() if self._clock
                               else datetime.now(timezone.utc))
        _aware("now", now_snapshot)
        identity_fp, request_fp = self._fingerprints(
            mode=mode, task_id=task_id, plans=plans,
            input_snapshot=input_snapshot, input_version=input_version,
            attempt=attempt, expires_at=expires_at,
            member_timeout_s=member_timeout_s,
            overall_timeout_s=overall_timeout_s,
            contract=contract, summarizer=summarizer)
        if idempotency_key is not None and (
                not isinstance(idempotency_key, str)
                or not idempotency_key.strip()):
            raise Stage1ValidationError(
                "idempotency_key must be a non-empty string or None")
        key = idempotency_key or f"stage1:{request_fp}"
        run_id = "run-" + hashlib.sha256(
            f"{key}\n{request_fp}".encode("utf-8")).hexdigest()[:32]

        with self._run_lock:
            with self._state_lock:
                cached = self._by_key.get(key)
            if cached is not None:
                cached_fp, cached_result = cached
                if cached_fp != request_fp:
                    raise Stage1ConflictError(
                        "idempotency_key reused with a different payload; "
                        "failing closed, nothing executed")
                if cached_result is None:
                    raise Stage1ExpiredError(
                        "request already rejected as expired; "
                        "nothing executed")
                return cached_result

            with self._state_lock:
                known = self._tasks.get(task_id)
            if known is not None:
                known_identity, last_attempt = known
                if known_identity != identity_fp:
                    raise Stage1ConflictError(
                        "task_id reused with a changed task identity "
                        "(mode/members/input/quota demand); failing closed")
                if attempt != last_attempt + 1:
                    raise Stage1ConflictError(
                        f"attempt {attempt} out of sequence for task "
                        f"(last attempt {last_attempt}); failing closed")
            elif attempt != 1:
                raise Stage1ConflictError(
                    "first execution of a task must be attempt 1")

            if expires_at is not None and now_snapshot >= expires_at:
                with self._state_lock:
                    self._by_key[key] = (request_fp, None)
                raise Stage1ExpiredError(
                    "request expired before execution; no quota, context "
                    "or provider side effects")

            token = cancel_token or CancelToken()
            deadline = (time.monotonic() + overall_timeout_s
                        if overall_timeout_s is not None else None)
            records: Dict[str, MemberRunRecord] = {}
            records_lock = threading.Lock()

            def make_spec(plan: MemberPlan) -> MemberSpec:
                return MemberSpec(
                    member_id=plan.member_id, session_id=plan.session_id,
                    execute=lambda request, _plan=plan: self._execute_member(
                        plan=_plan, request=request, task_id=task_id,
                        run_id=run_id, now=now_snapshot,
                        expires_at=expires_at, token=token,
                        deadline=deadline, records=records,
                        records_lock=records_lock))

            specs = [make_spec(p) for p in plans]
            if mode == "parallel":
                bounded = self._orchestrator.parallel(
                    task_id=task_id, members=specs,
                    input_snapshot=input_snapshot,
                    input_version=input_version, run_id=run_id,
                    cancel_token=token,
                    member_timeout_s=member_timeout_s,
                    overall_timeout_s=overall_timeout_s)
            else:
                assert contract is not None and summarizer is not None
                bounded = self._orchestrator.review(
                    task_id=task_id, author=specs[0], reviewers=specs[1:],
                    summarizer=summarizer, summarizer_id=summarizer_id,
                    contract=contract, input_snapshot=input_snapshot,
                    input_version=input_version, run_id=run_id,
                    cancel_token=token,
                    member_timeout_s=member_timeout_s,
                    overall_timeout_s=overall_timeout_s)

            with records_lock:
                done = dict(records)
            final_records: List[MemberRunRecord] = []
            outcomes = {o.member_id: o for o in bounded.outcomes}
            for plan in plans:
                if plan.member_id in done:
                    final_records.append(done[plan.member_id])
                else:
                    # Never invoked (cancelled/timed-out while queued,
                    # or skipped): by construction it made no quota,
                    # context, or provider call in this attempt.
                    outcome = outcomes.get(plan.member_id)
                    status = outcome.status.value if outcome else "not_started"
                    final_records.append(MemberRunRecord(
                        member_id=plan.member_id,
                        session_id=plan.session_id, status=status,
                        context_fingerprint=context_fingerprint(plan.bundle),
                        error=outcome.error if outcome else "not started"))
            result = Stage1Result(
                mode=mode, task_id=task_id, run_id=run_id, attempt=attempt,
                idempotency_key=key, request_fingerprint=request_fp,
                status=bounded.status, bounded=bounded,
                records=tuple(final_records))
            with self._state_lock:
                self._by_key[key] = (request_fp, result)
                self._tasks[task_id] = (identity_fp, attempt)
            return result

    # -- per-member composition -------------------------------------------------

    def _gate(self, *, token: CancelToken, deadline: Optional[float],
              expires_at: Optional[datetime], now: datetime,
              stage: str) -> None:
        if token.is_cancelled:
            raise Stage1MemberError(f"cancelled before {stage}")
        if deadline is not None and time.monotonic() >= deadline:
            raise Stage1MemberError(f"deadline exceeded before {stage}")
        current = self._clock() if self._clock else now
        if expires_at is not None and current >= expires_at:
            raise Stage1MemberError(f"request expired before {stage}")

    def _event(self, kind: str, plan: MemberPlan, provider: str,
               account_id: str) -> None:
        with self._state_lock:
            self._adapter_events.append({
                "kind": kind, "member_id": plan.member_id,
                "provider": provider, "account_id": account_id})

    def _execute_member(self, *, plan: MemberPlan, request: MemberRequest,
                        task_id: str, run_id: str, now: datetime,
                        expires_at: Optional[datetime], token: CancelToken,
                        deadline: Optional[float],
                        records: Dict[str, MemberRunRecord],
                        records_lock: threading.Lock) -> Any:
        bundle_fp = context_fingerprint(plan.bundle)
        record_fields: Dict[str, Any] = {
            "member_id": plan.member_id, "session_id": plan.session_id,
            "context_fingerprint": bundle_fp}
        quota_task_id = f"{task_id}:{plan.member_id}"
        selection: Optional[SelectionResult] = None
        reserved = False
        outcome_recorded = False

        def finish(status: str, error: Optional[str] = None) -> MemberRunRecord:
            record = MemberRunRecord(
                status=status, error=error, **record_fields)
            with records_lock:
                records[plan.member_id] = record
            return record

        def record_quota(error_class: ErrorClass) -> None:
            nonlocal outcome_recorded
            if outcome_recorded:
                return
            outcome_recorded = True
            self._quota.record_outcome(
                quota_task_id, error_class=error_class, now=now,
                retry_after_s=plan.retry_after_s)
            record_fields["quota_outcome"] = error_class.value

        try:
            self._gate(token=token, deadline=deadline,
                       expires_at=expires_at, now=now, stage="quota")
            selection = self._quota.select_and_reserve(
                quota_task_id, now=now, cost=plan.cost,
                provider=plan.provider, quota_unit=plan.quota_unit,
                pinned_account_id=plan.pinned_account_id,
                pinned_provider=plan.pinned_provider)
            record_fields["selection_reasons"] = selection.reason_chain
            record_fields["provider"] = selection.selected_provider
            record_fields["account_id"] = selection.selected_account_id

            if selection.already_started:
                last = selection.attempt_history[-1] \
                    if selection.attempt_history else None
                last_status = last.status if last else "unknown"
                if last_status == "completed":
                    with self._state_lock:
                        cached = self._completed.get(
                            (task_id, plan.member_id))
                    if cached is None:
                        finish("already_started",
                               "member already completed outside this "
                               "instance; no cached output, failing closed")
                        raise Stage1MemberError(
                            "already completed; no cached output")
                    cached_fp, cached_output, c_provider, c_account = cached
                    if cached_fp != bundle_fp:
                        finish("already_started",
                               "context fingerprint changed after member "
                               "completed; refusing to resubmit or replay")
                        raise Stage1MemberError(
                            "fingerprint changed after completion")
                    record_fields.update({
                        "provider": c_provider, "account_id": c_account,
                        "context_action": "already_completed"})
                    finish("already_completed")
                    return copy.deepcopy(cached_output)
                finish("already_started",
                       f"member assignment already {last_status}; "
                       "no migration, no resend")
                raise Stage1MemberError(
                    f"member already {last_status}; failing closed")

            if not selection.selected or not selection.reserved:
                finish("no_quota",
                       "no eligible account (see selection_reasons); "
                       "no context delivery, no provider call")
                raise Stage1MemberError("no eligible quota account")
            reserved = True
            provider = selection.selected_provider
            account_id = selection.selected_account_id
            assert provider is not None and account_id is not None

            # Context delivery (dedup): reference sends nothing.
            try:
                self._gate(token=token, deadline=deadline,
                           expires_at=expires_at, now=now,
                           stage="context delivery")
            except Stage1MemberError:
                record_quota(ErrorClass.TIMEOUT_PRE_SUBMIT)
                raise
            def send(decision: Decision) -> None:
                prompt = render_prompt(decision)
                if self._context_sender is not None:
                    self._context_sender(decision, prompt)
                with self._state_lock:
                    self._delivered_contexts.append({
                        "task_id": task_id, "member_id": plan.member_id,
                        "action": decision.action,
                        "fingerprint": decision.fingerprint,
                        "changed_sections": list(decision.changed_sections),
                        "idempotency_key": decision.idempotency_key})
            try:
                decision = self._deduper.deliver(
                    task_id, plan.member_id, plan.bundle, send)
            except SendNotDeliveredError as exc:
                record_fields["context_action"] = "not_delivered"
                record_quota(ErrorClass.NETWORK_PRE_SUBMIT)
                finish("failed", f"context definitely not delivered: {exc}")
                raise Stage1MemberError(
                    "context definitely not delivered") from exc
            except DeliveryUnknownError as exc:
                record_fields["context_action"] = "delivery_unknown"
                record_quota(ErrorClass.SUBMISSION_UNKNOWN)
                finish("submission_unknown",
                       "context delivery outcome unknown; provider not "
                       "called, resend blocked until reconcile")
                raise Stage1MemberError(
                    "context delivery unknown") from exc
            except Exception as exc:
                # Indeterminate history / ledger failure: nothing was
                # sent by us, but prior delivery may exist.  Fail closed.
                record_fields["context_action"] = "indeterminate"
                record_quota(ErrorClass.SUBMISSION_UNKNOWN)
                finish("submission_unknown",
                       f"context history indeterminate "
                       f"({type(exc).__name__}); provider not called")
                raise Stage1MemberError(
                    "context history indeterminate") from exc
            record_fields.update({
                "context_action": decision.action,
                "context_fingerprint": decision.fingerprint,
                "changed_sections": tuple(decision.changed_sections),
                "context_idempotency_key": decision.idempotency_key})

            # Provider call: last gate immediately before submit.
            try:
                self._gate(token=token, deadline=deadline,
                           expires_at=expires_at, now=now,
                           stage="provider submit")
            except Stage1MemberError:
                record_quota(ErrorClass.TIMEOUT_PRE_SUBMIT)
                raise
            try:
                adapter = self._adapter_factory(plan, provider, account_id,
                                                now)
            except Exception as exc:
                record_quota(ErrorClass.NETWORK_PRE_SUBMIT)
                finish("failed",
                       f"adapter factory failed pre-submit "
                       f"({type(exc).__name__})")
                raise Stage1MemberError("adapter factory failed") from exc
            self._event("factory", plan, provider, account_id)
            if getattr(adapter, "provider", None) != provider or \
                    getattr(adapter, "account_key", None) != account_id or \
                    not callable(getattr(adapter, "submit", None)) or \
                    not callable(getattr(adapter, "poll", None)):
                record_quota(ErrorClass.INVALID_REQUEST)
                finish("failed",
                       "adapter identity mismatch with quota selection; "
                       "submit not called")
                raise Stage1MemberError("adapter identity mismatch")

            adapter_run_id = f"{run_id}-{plan.member_id}"
            states: List[str] = []
            submit_calls = 0
            poll_calls = 0

            def check_snapshot(snapshot: Any,
                               previous: Optional[AdapterResult],
                               ) -> AdapterResult:
                if not isinstance(snapshot, AdapterResult):
                    raise Stage1MemberError(
                        "adapter returned a malformed (non-AdapterResult) "
                        "snapshot")
                if (snapshot.provider, snapshot.account_key,
                        snapshot.task_id, snapshot.run_id) != (
                            provider, account_id, task_id, adapter_run_id):
                    raise Stage1MemberError(
                        "adapter snapshot identity mismatch")
                if previous is not None:
                    validate_transition(previous, snapshot)
                return snapshot

            try:
                submit_calls += 1
                self._event("submit", plan, provider, account_id)
                current = check_snapshot(
                    adapter.submit(task_id, adapter_run_id), None)
                states.append(current.state.value)
                polls = 0
                while not is_terminal(current.state) and \
                        current.state is not AdapterState.SUBMISSION_UNKNOWN:
                    if polls >= self._max_polls:
                        raise Stage1MemberError(
                            f"adapter still {current.state.value} after "
                            f"{self._max_polls} polls; outcome unknown, "
                            "no resend")
                    polls += 1
                    poll_calls += 1
                    self._event("poll", plan, provider, account_id)
                    current = check_snapshot(
                        adapter.poll(task_id, adapter_run_id), current)
                    states.append(current.state.value)
            except Stage1MemberError as exc:
                record_fields.update({
                    "adapter_states": tuple(states),
                    "submit_calls": submit_calls, "poll_calls": poll_calls})
                record_quota(ErrorClass.SUBMISSION_UNKNOWN)
                finish("submission_unknown", str(exc))
                raise
            except Exception as exc:
                # Submit/poll raised or transition was illegal: the
                # submission may have landed.  Fail closed.
                record_fields.update({
                    "adapter_states": tuple(states),
                    "submit_calls": submit_calls, "poll_calls": poll_calls})
                record_quota(ErrorClass.SUBMISSION_UNKNOWN)
                finish("submission_unknown",
                       f"adapter call failed ({type(exc).__name__}); "
                       "submission outcome unknown, no resend")
                raise Stage1MemberError(
                    "adapter outcome unknown") from exc
            record_fields.update({
                "adapter_states": tuple(states),
                "submit_calls": submit_calls, "poll_calls": poll_calls})

            if current.state is AdapterState.SUBMISSION_UNKNOWN:
                record_quota(ErrorClass.SUBMISSION_UNKNOWN)
                finish("submission_unknown",
                       "adapter reports submission_unknown; no switch, "
                       "no resend until reconcile")
                raise Stage1MemberError("submission_unknown")
            if current.state is AdapterState.FAILED:
                if current.error_class in _PRE_SUBMIT_ADAPTER_ERRORS:
                    record_quota(ErrorClass(current.error_class.value))
                    finish("failed",
                           f"adapter failed pre-submit: "
                           f"{current.error_class.value}")
                else:
                    record_quota(ErrorClass.SUBMISSION_UNKNOWN)
                    finish("submission_unknown",
                           f"adapter failed with non-pre-submit error "
                           f"{current.error_class.value}; failing closed")
                raise Stage1MemberError(
                    f"adapter failed: {current.error_class.value}")
            if current.state is not AdapterState.COMPLETED:
                record_quota(ErrorClass.SUBMISSION_UNKNOWN)
                finish("submission_unknown",
                       f"adapter ended in unexpected state "
                       f"{current.state.value}")
                raise Stage1MemberError("unexpected adapter state")

            # Transport completed: quota success is a fact even if the
            # local responder then fails.
            record_quota(ErrorClass.NONE)
            try:
                output = plan.responder(request, current) \
                    if plan.responder is not None \
                    else copy.deepcopy(plan.output)
            except Exception as exc:
                finish("failed",
                       f"responder failed after transport completion "
                       f"({type(exc).__name__}: {exc})")
                raise Stage1MemberError("responder failed") from exc
            with self._state_lock:
                self._completed[(task_id, plan.member_id)] = (
                    bundle_fp, copy.deepcopy(output), provider, account_id)
            finish("succeeded")
            return output
        except Stage1MemberError:
            with records_lock:
                recorded = plan.member_id in records
            if not recorded:
                # Gate failures before quota/context/provider.
                finish("cancelled" if token.is_cancelled else "failed",
                       "stopped before provider submit; no provider call")
            raise
        except Exception as exc:
            # Unexpected composition failure: if we hold a reservation
            # and have not recorded an outcome, fail closed.
            if reserved and not outcome_recorded:
                try:
                    record_quota(ErrorClass.SUBMISSION_UNKNOWN)
                except Exception:
                    pass
            with records_lock:
                recorded = plan.member_id in records
            if not recorded:
                finish("failed",
                       f"unexpected integration failure "
                       f"({type(exc).__name__}: {exc})")
            raise Stage1MemberError(
                f"unexpected integration failure: {exc}") from exc
