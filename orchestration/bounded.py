#!/usr/bin/env python3
"""AMOS P2-A: bounded multi-agent orchestration (Mock / offline).

Taskbook: ``REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md`` section 4.
Pure standard library.  Member execution is an injected callable
(``MemberSpec.execute``); this module never contacts a real account,
provider or production system, and holds no credentials.

One control plane
-----------------
The caller (Muse/GPT control plane) owns the task, its permissions and
its acceptance criteria.  Members only produce outputs/opinions for the
exact ``task_id`` / ``run_id`` / input snapshot they were handed:

* ``parallel`` -- members run independently on the *same* input snapshot
  (identical ``input_fingerprint``), under a hard parallelism cap.
* ``review``   -- author draft -> independent reviewers -> control-plane
  summarizer.  Reviewers receive the :class:`TaskContract` read-only;
  an attempt to return rewritten permissions / acceptance criteria /
  a final verdict is a policy violation: that review is discarded,
  recorded, and never reaches the summarizer as an opinion.  Reviewer
  opinions (:class:`ReviewOpinion`, recommendation only) and the final
  verdict (:class:`FinalVerdict`, decided by the summarizer) are
  separate types in separate fields.
* ``relay``    -- a chain with a fixed hop cap (hard ceiling
  :data:`MAX_HOPS_LIMIT`), repeat-participant / cycle detection, and
  explicit hand-back to the control plane (``returned_to_control``)
  when the cap or a cycle stops the chain.  No open-ended A2A loop.

Bounds and failure semantics
----------------------------
* Parallelism cap: per run and across concurrent runs sharing one
  :class:`BoundedOrchestrator` (a shared semaphore).
* Same member + same session is serial, across runs too: a per
  ``(member_id, session_id)`` lock is held for the whole execution.
  Different sessions of one member may run in parallel.
* Per-member timeout (from execution start) and overall timeout (from
  run start).  Threads cannot be killed, so a timed-out / cancelled
  member that ignores its :class:`CancelToken` keeps running in the
  background *and keeps holding its session lock* until it returns;
  the orchestrator reports it ``timed_out`` / ``cancelled`` promptly
  and later work for that session queues behind the zombie rather
  than violating serialisation.  Cooperative members poll
  ``request.cancel_token``.
* Cancellation: checked before a member starts (queued members never
  execute) and exposed to running members via the token.
* No late starts: each slot has a pending/running/expired/cancelled
  state guarded by its own lock.  The coordinator terminalising a
  still-pending slot (overall timeout / cancellation) and the worker
  transitioning into user code are mutually exclusive: the worker
  re-checks slot state, the absolute run deadline and the cancel token
  atomically after acquiring the semaphore and session lock,
  immediately before invoking the member.  A member that was queued on
  the semaphore or a session lock therefore never executes after its
  run has already returned ``timed_out`` / ``cancelled``.  (A member
  that had already started may still finish as a zombie; see above.)
* Failure isolation: one member raising / timing out / being cancelled
  never cancels or corrupts the others.  Aggregate status is honest:
  all succeed -> ``succeeded``; some succeed and some do not (or the
  flow stopped early) -> ``partial``; none succeed -> ``failed`` /
  ``cancelled`` / ``timed_out``.  A single failure is never reported
  as overall success.
* Every outcome carries member identity, session, ``task_id``,
  ``run_id``, ``input_version`` and the input snapshot fingerprint.
* Input snapshots must be JSON-shaped (dict/list/str/number/bool/None);
  credential-shaped keys are rejected before any fingerprint or member
  sees the snapshot, and each member receives its own deep copy, so a
  member mutating its copy cannot affect peers or the recorded
  fingerprint.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "MAX_HOPS_LIMIT",
    "BoundedOrchestrator",
    "BoundedResult",
    "CancelToken",
    "FinalVerdict",
    "MemberOutcome",
    "MemberRequest",
    "MemberSpec",
    "MemberStatus",
    "ParallelResult",
    "PolicyViolationError",
    "RelayResult",
    "RelayStep",
    "ReviewOpinion",
    "ReviewResult",
    "ReviewSummaryRequest",
    "RunStatus",
    "TaskContract",
    "snapshot_fingerprint",
]

#: Hard ceiling for relay hops; callers may ask for less, never more.
MAX_HOPS_LIMIT = 32

_UNSET = object()

_CREDENTIAL_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|authorization|credential|cookie|session[_-]?key)",
    re.IGNORECASE,
)

# Bounds for reviewer opinion fields (dataclass and mapping paths alike).
_MAX_RECOMMENDATION_LEN = 256
_MAX_COMMENTS_LEN = 10_000
_MAX_FINDINGS = 100
_MAX_FINDING_LEN = 2_000

# Keys a reviewer may never use to rewrite the task or decide it.
_REVIEW_FORBIDDEN_KEYS = frozenset({
    "permissions", "task_permissions", "permission",
    "acceptance_criteria", "acceptance", "criteria",
    "contract", "task_contract",
    "final_verdict", "decision", "verdict",
})


class PolicyViolationError(Exception):
    """A member tried to exceed its role (e.g. reviewer rewriting terms)."""


class MemberStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"  # never started because an earlier phase failed


class RunStatus(str, Enum):
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class CancelToken:
    """Cooperative cancellation shared by a run and its members."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        """Block until cancelled or timeout; True if cancelled."""
        return self._event.wait(timeout)


# --------------------------------------------------------------------------
# Input snapshot canonicalisation / fingerprint
# --------------------------------------------------------------------------

def _canonical(value: Any, path: str = "$") -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"input snapshot: non-finite number at {path}")
        return value
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise ValueError(
                    f"input snapshot: non-string key at {path}")
            if _CREDENTIAL_KEY_RE.search(key):
                # Name the path only, never the value.
                raise ValueError(
                    f"input snapshot: credential-shaped key at {path}.{key}")
            out[key] = _canonical(item, f"{path}.{key}")
        return out
    if isinstance(value, (list, tuple)):
        return [_canonical(v, f"{path}[{i}]") for i, v in enumerate(value)]
    raise ValueError(
        f"input snapshot: unsupported type {type(value).__name__} at {path}")


def snapshot_fingerprint(snapshot: Any) -> str:
    """Stable sha256 fingerprint of a JSON-shaped input snapshot."""
    canonical = _canonical(snapshot)
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(
        b"amos-bounded-orchestration/v1\n" + blob).hexdigest()


# --------------------------------------------------------------------------
# Core types
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class TaskContract:
    """Permissions + acceptance criteria, owned by the control plane.

    Frozen with tuple fields: members receive it read-only and cannot
    mutate it in place; returning rewritten terms is a policy violation
    (see ``review``).
    """

    permissions: Tuple[str, ...] = ()
    acceptance_criteria: Tuple[str, ...] = ()
    fingerprint: str = field(init=False)

    def __post_init__(self) -> None:
        perms = tuple(self.permissions)
        criteria = tuple(self.acceptance_criteria)
        for name, seq in (("permissions", perms),
                          ("acceptance_criteria", criteria)):
            if not all(isinstance(x, str) and x for x in seq):
                raise ValueError(f"contract {name} must be non-empty strings")
        object.__setattr__(self, "permissions", perms)
        object.__setattr__(self, "acceptance_criteria", criteria)
        object.__setattr__(self, "fingerprint", snapshot_fingerprint({
            "permissions": list(perms),
            "acceptance_criteria": list(criteria),
        }))


@dataclass(frozen=True)
class MemberSpec:
    """A member: identity + session + injected (mock) executor."""

    member_id: str
    session_id: str
    execute: Callable[["MemberRequest"], Any]

    def __post_init__(self) -> None:
        if not isinstance(self.member_id, str) or not self.member_id:
            raise ValueError("member_id must be a non-empty string")
        if not isinstance(self.session_id, str) or not self.session_id:
            raise ValueError("session_id must be a non-empty string")
        if not callable(self.execute):
            raise ValueError("execute must be callable")


@dataclass(frozen=True)
class MemberRequest:
    """Everything a member is handed for one unit of work."""

    task_id: str
    run_id: str
    member_id: str
    session_id: str
    mode: str               # parallel | review | relay
    phase: str              # produce | draft | review | summarize | hop
    input_snapshot: Any     # this member's own deep copy
    input_version: str
    input_fingerprint: str  # fingerprint of input_snapshot as handed over
    snapshot_fingerprint: str  # fingerprint of the run's original snapshot
    cancel_token: CancelToken = field(repr=False)
    contract: Optional[TaskContract] = None
    payload: Any = None     # phase data (draft for reviewers, hop input...)
    hop: Optional[int] = None  # 1-based, relay only


@dataclass(frozen=True)
class MemberOutcome:
    member_id: str
    session_id: str
    task_id: str
    run_id: str
    mode: str
    phase: str
    input_version: str
    input_fingerprint: str
    snapshot_fingerprint: str
    status: MemberStatus
    output: Any = None
    error: Optional[str] = None   # "TypeName: message", never a secret dump
    hop: Optional[int] = None
    duration_s: Optional[float] = None

    @property
    def succeeded(self) -> bool:
        return self.status is MemberStatus.SUCCEEDED

    def to_dict(self) -> Dict[str, Any]:
        return {
            "member_id": self.member_id,
            "session_id": self.session_id,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "mode": self.mode,
            "phase": self.phase,
            "input_version": self.input_version,
            "input_fingerprint": self.input_fingerprint,
            "snapshot_fingerprint": self.snapshot_fingerprint,
            "status": self.status.value,
            "output": _jsonable(self.output),
            "error": self.error,
            "hop": self.hop,
            "duration_s": self.duration_s,
        }


def _jsonable(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


@dataclass(frozen=True)
class BoundedResult:
    mode: str
    task_id: str
    run_id: str
    input_version: str
    input_fingerprint: str  # run snapshot fingerprint
    status: RunStatus
    outcomes: Tuple[MemberOutcome, ...] = ()
    reason: str = ""
    returned_to_control: bool = False

    @property
    def succeeded(self) -> bool:
        return self.status is RunStatus.SUCCEEDED

    @property
    def partial(self) -> bool:
        return self.status is RunStatus.PARTIAL

    def outcome_for(self, member_id: str) -> MemberOutcome:
        for outcome in self.outcomes:
            if outcome.member_id == member_id:
                return outcome
        raise KeyError(member_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "input_version": self.input_version,
            "input_fingerprint": self.input_fingerprint,
            "status": self.status.value,
            "reason": self.reason,
            "returned_to_control": self.returned_to_control,
            "outcomes": [o.to_dict() for o in self.outcomes],
        }


@dataclass(frozen=True)
class ParallelResult(BoundedResult):
    pass


@dataclass(frozen=True)
class ReviewOpinion:
    """A reviewer's recommendation.  Never the final verdict."""

    member_id: str
    session_id: str
    task_id: str
    run_id: str
    input_version: str
    input_fingerprint: str
    recommendation: str
    comments: str = ""
    findings: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "member_id": self.member_id,
            "session_id": self.session_id,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "input_version": self.input_version,
            "input_fingerprint": self.input_fingerprint,
            "recommendation": self.recommendation,
            "comments": self.comments,
            "findings": list(self.findings),
        }


@dataclass(frozen=True)
class FinalVerdict:
    """The control plane's decision, separate from reviewer opinions."""

    verdict: str
    rationale: str
    decided_by: str
    task_id: str
    run_id: str
    input_version: str
    input_fingerprint: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict,
            "rationale": self.rationale,
            "decided_by": self.decided_by,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "input_version": self.input_version,
            "input_fingerprint": self.input_fingerprint,
        }


@dataclass(frozen=True)
class ReviewSummaryRequest:
    """Handed to the control-plane summarizer (not a member)."""

    task_id: str
    run_id: str
    input_snapshot: Any
    input_version: str
    input_fingerprint: str
    contract: TaskContract
    draft: Any
    draft_outcome: MemberOutcome
    opinions: Tuple[ReviewOpinion, ...]
    reviewer_outcomes: Tuple[MemberOutcome, ...]
    cancel_token: CancelToken = field(repr=False)


@dataclass(frozen=True)
class ReviewResult(BoundedResult):
    contract: Optional[TaskContract] = None
    draft: Any = None
    opinions: Tuple[ReviewOpinion, ...] = ()
    final_verdict: Optional[FinalVerdict] = None
    violations: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data.update({
            "contract_fingerprint":
                self.contract.fingerprint if self.contract else None,
            "draft": _jsonable(self.draft),
            "opinions": [o.to_dict() for o in self.opinions],
            "final_verdict":
                self.final_verdict.to_dict() if self.final_verdict else None,
            "violations": list(self.violations),
        })
        return data


@dataclass(frozen=True)
class RelayStep:
    """A relay member may return this to steer/stop the chain."""

    output: Any = None
    done: bool = False
    next_member_id: Optional[str] = None


@dataclass(frozen=True)
class RelayResult(BoundedResult):
    visited: Tuple[str, ...] = ()
    hops_executed: int = 0
    max_hops: int = 0
    final_output: Any = None

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data.update({
            "visited": list(self.visited),
            "hops_executed": self.hops_executed,
            "max_hops": self.max_hops,
            "final_output": _jsonable(self.final_output),
        })
        return data


# --------------------------------------------------------------------------
# Orchestrator
# --------------------------------------------------------------------------

class _Slot:
    """One member unit with an atomic start/expiry state.

    State transitions happen under ``_lock`` so the coordinator
    terminalising a pending slot (overall timeout / cancellation) and
    the worker transitioning into user code cannot race past each
    other: whichever takes the lock first wins.  If the coordinator
    wins, the worker later finds the slot expired/cancelled and never
    invokes the member; if the worker wins (before the deadline), the
    member legitimately started and may finish as a zombie.
    """

    __slots__ = ("spec", "request", "future", "started_at", "outcome",
                 "_lock", "_state")

    def __init__(self, spec: MemberSpec, request: MemberRequest) -> None:
        self.spec = spec
        self.request = request
        self.future = None
        self.started_at: Optional[float] = None
        self.outcome: Optional[MemberOutcome] = None
        self._lock = threading.Lock()
        # pending -> running | expired | cancelled
        self._state = "pending"

    def try_start(self, deadline: Optional[float],
                  token: CancelToken) -> Optional[str]:
        """Atomically commit to starting; None if started, else reason.

        Called by the worker after acquiring the semaphore and the
        session lock, immediately before invoking the member.
        """
        with self._lock:
            if self._state != "pending":
                return self._state  # "expired" | "cancelled"
            if token.is_cancelled:
                self._state = "cancelled"
                return "cancelled"
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                self._state = "expired"
                return "expired"
            self._state = "running"
            self.started_at = now
            return None

    def terminalise_pending(self, terminal_state: str) -> bool:
        """Expire/cancel iff still pending.  True if it will never run."""
        assert terminal_state in ("expired", "cancelled")
        with self._lock:
            if self._state != "pending":
                return False
            self._state = terminal_state
            return True


class BoundedOrchestrator:
    """Bounded parallel / review / relay over injected member callables."""

    def __init__(self, *, max_parallel: int = 4,
                 member_timeout_s: Optional[float] = 30.0,
                 overall_timeout_s: Optional[float] = None) -> None:
        if not isinstance(max_parallel, int) or isinstance(max_parallel, bool) \
                or max_parallel < 1:
            raise ValueError("max_parallel must be a positive int")
        self.max_parallel = max_parallel
        self.member_timeout_s = _check_timeout(
            member_timeout_s, "member_timeout_s")
        self.overall_timeout_s = _check_timeout(
            overall_timeout_s, "overall_timeout_s")
        self._semaphore = threading.BoundedSemaphore(max_parallel)
        self._session_locks: Dict[Tuple[str, str], threading.Lock] = {}
        self._session_locks_guard = threading.Lock()

    # -- public modes ------------------------------------------------------

    def parallel(self, *, task_id: str, members: Sequence[MemberSpec],
                 input_snapshot: Any, input_version: str = "1",
                 run_id: Optional[str] = None,
                 cancel_token: Optional[CancelToken] = None,
                 member_timeout_s: Any = _UNSET,
                 overall_timeout_s: Any = _UNSET) -> ParallelResult:
        """Independent members, same snapshot, capped parallelism."""
        members = _check_members(members)
        ctx = self._context(task_id, input_snapshot, input_version,
                            run_id, cancel_token)
        requests = [self._request(ctx, m, "parallel", "produce")
                    for m in members]
        outcomes = self._run(ctx, list(zip(members, requests)),
                             member_timeout_s, overall_timeout_s)
        status, reason = _aggregate(outcomes, ctx.token)
        return ParallelResult(
            mode="parallel", task_id=ctx.task_id, run_id=ctx.run_id,
            input_version=ctx.input_version,
            input_fingerprint=ctx.fingerprint, status=status,
            outcomes=tuple(outcomes), reason=reason,
            returned_to_control=status is not RunStatus.SUCCEEDED)

    def review(self, *, task_id: str, author: MemberSpec,
               reviewers: Sequence[MemberSpec],
               summarizer: Callable[[ReviewSummaryRequest], Any],
               contract: TaskContract,
               input_snapshot: Any, input_version: str = "1",
               run_id: Optional[str] = None,
               summarizer_id: str = "control_plane",
               cancel_token: Optional[CancelToken] = None,
               member_timeout_s: Any = _UNSET,
               overall_timeout_s: Any = _UNSET) -> ReviewResult:
        """Draft -> independent review -> control-plane summary.

        Reviewers must be distinct members and may not include the
        author.  A reviewer returning rewritten permissions / acceptance
        criteria / a final verdict (forbidden keys, even with unchanged
        values) fails that review with a recorded violation; the
        contract handed to the summarizer is always the original.
        If the author fails, reviewers and summarizer are skipped
        (recorded ``skipped``) and there is no verdict.  If some
        reviewers fail, the summarizer still decides from the surviving
        opinions but the run is ``partial``; if no reviewer succeeds,
        the summarizer is not called and there is no verdict.
        """
        if not isinstance(author, MemberSpec):
            raise ValueError("author must be a MemberSpec")
        reviewers = _check_members(reviewers, "reviewers")
        if not callable(summarizer):
            raise ValueError("summarizer must be callable")
        if not isinstance(contract, TaskContract):
            raise ValueError("contract must be a TaskContract")
        reviewer_ids = [r.member_id for r in reviewers]
        if len(set(reviewer_ids)) != len(reviewer_ids):
            raise ValueError("reviewers must be distinct members")
        if author.member_id in reviewer_ids:
            raise ValueError(
                "author may not review its own draft (independent review)")
        ctx = self._context(task_id, input_snapshot, input_version,
                            run_id, cancel_token)
        deadline = self._deadline(overall_timeout_s)

        draft_req = self._request(ctx, author, "review", "draft",
                                  contract=contract)
        (draft_outcome,) = self._run(
            ctx, [(author, draft_req)], member_timeout_s,
            overall_timeout_s, deadline=deadline)
        outcomes: List[MemberOutcome] = [draft_outcome]

        def skipped(spec: MemberSpec, phase: str) -> MemberOutcome:
            return self._outcome(ctx, spec, "review", phase,
                                 MemberStatus.SKIPPED,
                                 error="skipped: earlier phase did not succeed")

        if not draft_outcome.succeeded:
            outcomes.extend(skipped(r, "review") for r in reviewers)
            status, reason = _aggregate([draft_outcome], ctx.token,
                                        incomplete=True)
            return ReviewResult(
                mode="review", task_id=ctx.task_id, run_id=ctx.run_id,
                input_version=ctx.input_version,
                input_fingerprint=ctx.fingerprint, status=status,
                outcomes=tuple(outcomes),
                reason=reason or "draft did not succeed",
                returned_to_control=True, contract=contract)

        draft = copy.deepcopy(draft_outcome.output)
        review_pairs = []
        for reviewer in reviewers:
            req = self._request(
                ctx, reviewer, "review", "review", contract=contract,
                payload={
                    "draft": copy.deepcopy(draft),
                    "permissions": list(contract.permissions),
                    "acceptance_criteria": list(contract.acceptance_criteria),
                    "contract_fingerprint": contract.fingerprint,
                })
            review_pairs.append((reviewer, req))
        reviewer_outcomes = self._run(ctx, review_pairs, member_timeout_s,
                                      overall_timeout_s, deadline=deadline)
        outcomes.extend(reviewer_outcomes)

        opinions: List[ReviewOpinion] = []
        violations: List[str] = []
        checked: List[MemberOutcome] = []
        for reviewer, outcome in zip(reviewers, reviewer_outcomes):
            if not outcome.succeeded:
                checked.append(outcome)
                continue
            try:
                opinion, violation = _parse_opinion(ctx, reviewer, outcome)
            except Exception as exc:
                # Failure isolation: no malformed reviewer output, however
                # shaped, may escape review() as an exception.
                opinion, violation = None, (
                    f"reviewer {reviewer.member_id!r} returned a malformed "
                    f"opinion ({type(exc).__name__}); review discarded")
            if violation is not None:
                violations.append(violation)
                checked.append(MemberOutcome(
                    **{**outcome.__dict__, "status": MemberStatus.FAILED,
                       "output": None,
                       "error": f"PolicyViolationError: {violation}"}))
            else:
                assert opinion is not None
                opinions.append(opinion)
                checked.append(outcome)
        outcomes = [draft_outcome] + checked

        if ctx.token.is_cancelled:
            return ReviewResult(
                mode="review", task_id=ctx.task_id, run_id=ctx.run_id,
                input_version=ctx.input_version,
                input_fingerprint=ctx.fingerprint,
                status=RunStatus.CANCELLED, outcomes=tuple(outcomes),
                reason="cancelled", returned_to_control=True,
                contract=contract, draft=draft,
                opinions=tuple(opinions), violations=tuple(violations))
        if not opinions:
            return ReviewResult(
                mode="review", task_id=ctx.task_id, run_id=ctx.run_id,
                input_version=ctx.input_version,
                input_fingerprint=ctx.fingerprint,
                status=RunStatus.PARTIAL, outcomes=tuple(outcomes),
                reason="no reviewer produced a usable opinion; "
                       "summarizer not called",
                returned_to_control=True, contract=contract, draft=draft,
                violations=tuple(violations))

        summary_req = ReviewSummaryRequest(
            task_id=ctx.task_id, run_id=ctx.run_id,
            input_snapshot=copy.deepcopy(ctx.canonical),
            input_version=ctx.input_version,
            input_fingerprint=ctx.fingerprint, contract=contract,
            draft=copy.deepcopy(draft), draft_outcome=draft_outcome,
            opinions=tuple(opinions), reviewer_outcomes=tuple(checked),
            cancel_token=ctx.token)
        verdict, summary_error = self._summarize(
            ctx, summarizer, summarizer_id, summary_req,
            member_timeout_s, deadline)
        all_ok = all(o.succeeded for o in outcomes) and verdict is not None
        if all_ok:
            status, reason = RunStatus.SUCCEEDED, "all phases succeeded"
        elif ctx.token.is_cancelled:
            status, reason = RunStatus.CANCELLED, "cancelled"
        else:
            status = RunStatus.PARTIAL
            reason = summary_error or "some reviewers did not succeed"
        return ReviewResult(
            mode="review", task_id=ctx.task_id, run_id=ctx.run_id,
            input_version=ctx.input_version,
            input_fingerprint=ctx.fingerprint, status=status,
            outcomes=tuple(outcomes), reason=reason,
            returned_to_control=status is not RunStatus.SUCCEEDED,
            contract=contract, draft=draft, opinions=tuple(opinions),
            final_verdict=verdict, violations=tuple(violations))

    def relay(self, *, task_id: str, members: Sequence[MemberSpec],
              input_snapshot: Any, max_hops: int,
              input_version: str = "1", run_id: Optional[str] = None,
              cancel_token: Optional[CancelToken] = None,
              member_timeout_s: Any = _UNSET,
              overall_timeout_s: Any = _UNSET) -> RelayResult:
        """Bounded chain: each hop's output feeds the next participant.

        Participants run in list order unless a member returns
        :class:`RelayStep` / ``{"output":..., "done":..., 
        "next_member_id":...}``.  A participant may appear at most
        once: routing back to an already-visited member (or listing
        one twice) stops the chain as a detected cycle *before* the
        repeat executes.  At most ``max_hops`` hops execute
        (``1 <= max_hops <= MAX_HOPS_LIMIT``); hitting the cap or a
        cycle returns control explicitly with ``partial`` status when
        earlier hops succeeded -- never as success.
        """
        members = _check_members(members)
        if not isinstance(max_hops, int) or isinstance(max_hops, bool) \
                or not 1 <= max_hops <= MAX_HOPS_LIMIT:
            raise ValueError(
                f"max_hops must be an int in [1, {MAX_HOPS_LIMIT}]")
        by_id: Dict[str, MemberSpec] = {}
        for member in members:
            if member.member_id in by_id:
                raise ValueError(
                    f"duplicate relay participant {member.member_id!r} "
                    "would be a repeat/cycle")
            by_id[member.member_id] = member
        ctx = self._context(task_id, input_snapshot, input_version,
                            run_id, cancel_token)
        deadline = self._deadline(overall_timeout_s)

        outcomes: List[MemberOutcome] = []
        visited: List[str] = []
        payload: Any = copy.deepcopy(ctx.canonical)
        next_id: Optional[str] = members[0].member_id
        status: Optional[RunStatus] = None
        reason = ""
        final_output: Any = None

        while True:
            if next_id is None:  # chain finished within bounds
                status, reason = RunStatus.SUCCEEDED, "relay completed"
                break
            if ctx.token.is_cancelled:
                # Never start another hop after cancellation, even if the
                # previous hop returned success just as cancel landed.
                status, reason = RunStatus.CANCELLED, "cancelled"
                break
            if next_id in visited:
                status = RunStatus.PARTIAL if outcomes else RunStatus.FAILED
                reason = (f"cycle detected: participant {next_id!r} "
                          "already visited; repeat not executed")
                break
            if len(outcomes) >= max_hops:
                status = RunStatus.PARTIAL if outcomes else RunStatus.FAILED
                reason = (f"hop limit reached ({max_hops}); "
                          "returned to control plane")
                break
            spec = by_id.get(next_id)
            if spec is None:
                status = RunStatus.PARTIAL if outcomes else RunStatus.FAILED
                reason = f"unknown next participant {next_id!r}"
                break
            hop = len(outcomes) + 1
            hop_snapshot = {"snapshot": copy.deepcopy(ctx.canonical),
                            "hop_input": copy.deepcopy(payload)}
            try:
                hop_fingerprint = snapshot_fingerprint(hop_snapshot)
            except ValueError:
                # Previous output is not JSON-shaped; fingerprint its
                # repr so identity still changes with content.
                hop_fingerprint = hashlib.sha256(
                    b"amos-bounded-orchestration/v1:repr\n"
                    + repr(payload).encode("utf-8")).hexdigest()
            request = self._request(
                ctx, spec, "relay", "hop", payload=copy.deepcopy(payload),
                hop=hop, input_fingerprint=hop_fingerprint)
            (outcome,) = self._run(ctx, [(spec, request)],
                                   member_timeout_s, overall_timeout_s,
                                   deadline=deadline)
            outcomes.append(outcome)
            visited.append(spec.member_id)
            if not outcome.succeeded:
                if ctx.token.is_cancelled or \
                        outcome.status is MemberStatus.CANCELLED:
                    status, reason = RunStatus.CANCELLED, "cancelled"
                elif len(outcomes) > 1:
                    status = RunStatus.PARTIAL
                    reason = f"hop {hop} ({spec.member_id}) {outcome.status.value}"
                elif outcome.status is MemberStatus.TIMED_OUT:
                    status, reason = RunStatus.TIMED_OUT, "first hop timed out"
                else:
                    status, reason = RunStatus.FAILED, "first hop failed"
                break
            output, done, routed = _parse_relay_output(outcome.output)
            final_output = copy.deepcopy(output)
            if done:
                status, reason = RunStatus.SUCCEEDED, "relay completed (done)"
                break
            payload = output
            if routed is not None:
                next_id = routed
            else:
                index = [m.member_id for m in members].index(spec.member_id)
                next_id = (members[index + 1].member_id
                           if index + 1 < len(members) else None)

        assert status is not None
        return RelayResult(
            mode="relay", task_id=ctx.task_id, run_id=ctx.run_id,
            input_version=ctx.input_version,
            input_fingerprint=ctx.fingerprint, status=status,
            outcomes=tuple(outcomes), reason=reason,
            returned_to_control=status is not RunStatus.SUCCEEDED,
            visited=tuple(visited), hops_executed=len(outcomes),
            max_hops=max_hops, final_output=final_output)

    # -- internals ---------------------------------------------------------

    def _context(self, task_id, input_snapshot, input_version,
                 run_id, cancel_token) -> "_Context":
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("task_id must be a non-empty string")
        if not isinstance(input_version, (str, int)) \
                or isinstance(input_version, bool) or str(input_version) == "":
            raise ValueError("input_version must be a non-empty str/int")
        if run_id is not None and (not isinstance(run_id, str) or not run_id):
            raise ValueError("run_id must be a non-empty string")
        if cancel_token is not None and not isinstance(cancel_token, CancelToken):
            raise ValueError("cancel_token must be a CancelToken")
        canonical = _canonical(input_snapshot)  # rejects credential keys
        return _Context(
            task_id=task_id, run_id=run_id or uuid.uuid4().hex,
            input_version=str(input_version), canonical=canonical,
            fingerprint=snapshot_fingerprint(canonical),
            token=cancel_token or CancelToken())

    def _request(self, ctx, spec, mode, phase, *, contract=None,
                 payload=None, hop=None, input_fingerprint=None):
        return MemberRequest(
            task_id=ctx.task_id, run_id=ctx.run_id,
            member_id=spec.member_id, session_id=spec.session_id,
            mode=mode, phase=phase,
            input_snapshot=copy.deepcopy(ctx.canonical),
            input_version=ctx.input_version,
            input_fingerprint=input_fingerprint or ctx.fingerprint,
            snapshot_fingerprint=ctx.fingerprint,
            cancel_token=ctx.token, contract=contract,
            payload=payload, hop=hop)

    def _outcome(self, ctx, spec, mode, phase, status, *, output=None,
                 error=None, hop=None, duration_s=None,
                 input_fingerprint=None) -> MemberOutcome:
        return MemberOutcome(
            member_id=spec.member_id, session_id=spec.session_id,
            task_id=ctx.task_id, run_id=ctx.run_id, mode=mode, phase=phase,
            input_version=ctx.input_version,
            input_fingerprint=input_fingerprint or ctx.fingerprint,
            snapshot_fingerprint=ctx.fingerprint, status=status,
            output=output, error=error, hop=hop, duration_s=duration_s)

    def _deadline(self, overall_timeout_s: Any) -> Optional[float]:
        timeout = self.overall_timeout_s if overall_timeout_s is _UNSET \
            else _check_timeout(overall_timeout_s, "overall_timeout_s")
        return None if timeout is None else time.monotonic() + timeout

    def _session_lock(self, spec: MemberSpec) -> threading.Lock:
        key = (spec.member_id, spec.session_id)
        with self._session_locks_guard:
            return self._session_locks.setdefault(key, threading.Lock())

    def _run(self, ctx, pairs, member_timeout_s, overall_timeout_s,
             deadline=None) -> List[MemberOutcome]:
        """Run (spec, request) pairs under cap/timeout/cancel/serial rules."""
        member_timeout = self.member_timeout_s \
            if member_timeout_s is _UNSET else _check_timeout(
                member_timeout_s, "member_timeout_s")
        if deadline is None:
            deadline = self._deadline(overall_timeout_s)
        slots = [_Slot(spec, request) for spec, request in pairs]
        if not slots:
            return []
        executor = ThreadPoolExecutor(
            max_workers=min(self.max_parallel, len(slots)),
            thread_name_prefix="amos-bounded")
        try:
            for slot in slots:
                slot.future = executor.submit(
                    self._execute, ctx, slot, deadline)
            while True:
                now = time.monotonic()
                pending = False
                for slot in slots:
                    if slot.outcome is not None:
                        continue
                    assert slot.future is not None
                    if slot.future.done():
                        slot.outcome = slot.future.result()
                        continue
                    if ctx.token.is_cancelled:
                        # Atomically bar a still-pending slot from ever
                        # starting; a running slot is a zombie.  The
                        # shared token is not touched per-slot.
                        slot.terminalise_pending("cancelled")
                        slot.outcome = self._outcome(
                            ctx, slot.spec, slot.request.mode,
                            slot.request.phase, MemberStatus.CANCELLED,
                            error="cancelled before completion",
                            hop=slot.request.hop,
                            input_fingerprint=slot.request.input_fingerprint)
                        continue
                    if deadline is not None and now >= deadline:
                        # Same atomic bar for overall timeout: a waiter
                        # queued on the semaphore/session lock must not
                        # execute after this run returns timed_out.
                        slot.terminalise_pending("expired")
                        slot.outcome = self._outcome(
                            ctx, slot.spec, slot.request.mode,
                            slot.request.phase, MemberStatus.TIMED_OUT,
                            error="overall_timeout",
                            hop=slot.request.hop,
                            input_fingerprint=slot.request.input_fingerprint)
                        continue
                    if member_timeout is not None \
                            and slot.started_at is not None \
                            and now - slot.started_at >= member_timeout:
                        slot.outcome = self._outcome(
                            ctx, slot.spec, slot.request.mode,
                            slot.request.phase, MemberStatus.TIMED_OUT,
                            error="member_timeout",
                            hop=slot.request.hop,
                            input_fingerprint=slot.request.input_fingerprint)
                        continue
                    pending = True
                if not pending:
                    break
                time.sleep(0.002)
        finally:
            # Never block on a zombie: it keeps its session lock until it
            # returns, but the caller gets its bounded result now.
            executor.shutdown(wait=False, cancel_futures=True)
        return [slot.outcome for slot in slots]  # type: ignore[misc]

    def _execute(self, ctx, slot: _Slot,
                 deadline: Optional[float]) -> MemberOutcome:
        spec, request = slot.spec, slot.request

        def not_started(reason: str) -> MemberOutcome:
            if reason == "expired":
                status, error = MemberStatus.TIMED_OUT, "overall_timeout"
            else:
                status, error = (MemberStatus.CANCELLED,
                                 "cancelled before start")
            return self._outcome(
                ctx, spec, request.mode, request.phase, status,
                error=error, hop=request.hop,
                input_fingerprint=request.input_fingerprint)

        if ctx.token.is_cancelled:
            slot.terminalise_pending("cancelled")
            return not_started("cancelled")
        # Semaphore before session lock: a session holder already owns a
        # parallel slot and will finish, so no lock-ordering deadlock.
        with self._semaphore:
            with self._session_lock(spec):
                # Atomic start gate, after both waits and immediately
                # before user code: if the run deadline elapsed or the
                # coordinator already terminalised this slot while we
                # queued, the member must not execute.
                reason = slot.try_start(deadline, ctx.token)
                if reason is not None:
                    return not_started(reason)
                assert slot.started_at is not None
                try:
                    output = spec.execute(request)
                except Exception as exc:  # failure isolation
                    return self._outcome(
                        ctx, spec, request.mode, request.phase,
                        MemberStatus.FAILED,
                        error=f"{type(exc).__name__}: {exc}",
                        hop=request.hop,
                        duration_s=time.monotonic() - slot.started_at,
                        input_fingerprint=request.input_fingerprint)
                return self._outcome(
                    ctx, spec, request.mode, request.phase,
                    MemberStatus.SUCCEEDED, output=output,
                    hop=request.hop,
                    duration_s=time.monotonic() - slot.started_at,
                    input_fingerprint=request.input_fingerprint)

    def _summarize(self, ctx, summarizer, summarizer_id, request,
                   member_timeout_s, deadline):
        """Run the control-plane summarizer under the same bounds."""
        member_timeout = self.member_timeout_s \
            if member_timeout_s is _UNSET else _check_timeout(
                member_timeout_s, "member_timeout_s")
        if ctx.token.is_cancelled:
            return None, "cancelled before summary"
        box: Dict[str, Any] = {}

        def call() -> None:
            try:
                box["value"] = summarizer(request)
            except Exception as exc:  # summarizer failure -> partial
                box["error"] = f"{type(exc).__name__}: {exc}"

        thread = threading.Thread(target=call, name="amos-bounded-summary",
                                  daemon=True)
        started = time.monotonic()
        thread.start()
        while thread.is_alive():
            now = time.monotonic()
            if ctx.token.is_cancelled:
                return None, "cancelled during summary"
            if deadline is not None and now >= deadline:
                return None, "summary overall_timeout"
            if member_timeout is not None \
                    and now - started >= member_timeout:
                return None, "summary member_timeout"
            thread.join(0.002)
        if "error" in box:
            return None, f"summarizer failed: {box['error']}"
        raw = box.get("value")
        if isinstance(raw, Mapping):
            verdict = raw.get("verdict")
            rationale = str(raw.get("rationale", ""))
        elif isinstance(raw, str):
            verdict, rationale = raw, ""
        else:
            verdict, rationale = None, ""
        if not isinstance(verdict, str) or not verdict:
            return None, "summarizer returned no verdict"
        return FinalVerdict(
            verdict=verdict, rationale=rationale,
            decided_by=summarizer_id, task_id=ctx.task_id,
            run_id=ctx.run_id, input_version=ctx.input_version,
            input_fingerprint=ctx.fingerprint), None


@dataclass(frozen=True)
class _Context:
    task_id: str
    run_id: str
    input_version: str
    canonical: Any
    fingerprint: str
    token: CancelToken


def _check_timeout(value: Any, name: str) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number or None")
    return float(value)


def _check_members(members: Any, name: str = "members") -> List[MemberSpec]:
    if isinstance(members, (str, bytes)) or not isinstance(members, Sequence):
        raise ValueError(f"{name} must be a sequence of MemberSpec")
    members = list(members)
    if not members:
        raise ValueError(f"{name} must not be empty (no fake success)")
    if not all(isinstance(m, MemberSpec) for m in members):
        raise ValueError(f"{name} must contain only MemberSpec")
    return members


def _aggregate(outcomes: Sequence[MemberOutcome], token: CancelToken,
               *, incomplete: bool = False) -> Tuple[RunStatus, str]:
    if outcomes and all(o.succeeded for o in outcomes) and not incomplete:
        return RunStatus.SUCCEEDED, "all members succeeded"
    if token.is_cancelled:
        return RunStatus.CANCELLED, "cancelled"
    if any(o.succeeded for o in outcomes):
        failed = [o.member_id for o in outcomes if not o.succeeded]
        return RunStatus.PARTIAL, \
            f"partial: not succeeded: {', '.join(failed) or 'incomplete flow'}"
    if outcomes and all(o.status is MemberStatus.TIMED_OUT for o in outcomes):
        return RunStatus.TIMED_OUT, "all members timed out"
    if outcomes and all(o.status is MemberStatus.CANCELLED for o in outcomes):
        return RunStatus.CANCELLED, "all members cancelled"
    return RunStatus.FAILED, "no member succeeded"


def _validate_opinion_fields(
        recommendation: Any, comments: Any,
        findings: Any) -> Tuple[Optional[Tuple[str, ...]], Optional[str]]:
    """Validate recommendation/comments/findings types and bounds.

    Returns ``(normalised_findings, None)`` or ``(None, field_name)``.
    Findings must be a string or a bounded list/tuple of strings;
    mappings, bytes and every other shape are rejected (never iterated
    blindly, so malformed findings cannot raise out of ``review()``).
    """
    if not isinstance(recommendation, str) \
            or not recommendation.strip() \
            or len(recommendation) > _MAX_RECOMMENDATION_LEN:
        return None, "recommendation"
    if not isinstance(comments, str) or len(comments) > _MAX_COMMENTS_LEN:
        return None, "comments"
    if isinstance(findings, str):
        findings = (findings,)
    if not isinstance(findings, (list, tuple)) \
            or len(findings) > _MAX_FINDINGS \
            or not all(isinstance(f, str) and len(f) <= _MAX_FINDING_LEN
                       for f in findings):
        return None, "findings"
    return tuple(findings), None


def _parse_opinion(ctx, reviewer: MemberSpec,
                   outcome: MemberOutcome) -> Tuple[Optional[ReviewOpinion],
                                                     Optional[str]]:
    raw = outcome.output

    def discard(field_name: str) -> Tuple[None, str]:
        return None, (f"reviewer {reviewer.member_id!r} returned an "
                      f"opinion with invalid/mismatched {field_name}; "
                      "review discarded")

    def build(recommendation: Any, comments: Any,
              findings: Any) -> Tuple[Optional[ReviewOpinion],
                                       Optional[str]]:
        normalised, bad_field = _validate_opinion_fields(
            recommendation, comments, findings)
        if bad_field is not None:
            return discard(bad_field)
        # Always construct the opinion from the validated run context,
        # never pass a reviewer-supplied object through unchanged.
        return ReviewOpinion(
            member_id=reviewer.member_id, session_id=reviewer.session_id,
            task_id=ctx.task_id, run_id=ctx.run_id,
            input_version=ctx.input_version,
            input_fingerprint=ctx.fingerprint,
            recommendation=recommendation, comments=comments,
            findings=normalised), None

    if isinstance(raw, ReviewOpinion):
        # Every identity/fingerprint field must match this reviewer and
        # this run exactly (type included: equality against the expected
        # string rejects non-strings); any forgery discards the opinion.
        expected = {
            "member_id": reviewer.member_id,
            "session_id": reviewer.session_id,
            "task_id": ctx.task_id,
            "run_id": ctx.run_id,
            "input_version": ctx.input_version,
            "input_fingerprint": ctx.fingerprint,
        }
        for field_name, want in expected.items():
            got = getattr(raw, field_name)
            if not isinstance(got, str) or got != want:
                return discard(field_name)
        return build(raw.recommendation, raw.comments, raw.findings)
    if isinstance(raw, str):
        return build("comment", raw, ())
    if isinstance(raw, Mapping):
        forbidden = sorted(set(raw) & _REVIEW_FORBIDDEN_KEYS)
        if forbidden:
            return None, (f"reviewer {reviewer.member_id!r} attempted to "
                          f"rewrite/decide via keys {forbidden}; review "
                          "discarded, contract unchanged")
        recommendation = raw.get("recommendation",
                                 raw.get("suggested_verdict",
                                         raw.get("verdict_suggestion")))
        return build(recommendation, raw.get("comments", ""),
                     raw.get("findings", ()))
    return None, (f"reviewer {reviewer.member_id!r} returned unsupported "
                  f"opinion type {type(raw).__name__}; review discarded")


def _parse_relay_output(raw: Any) -> Tuple[Any, bool, Optional[str]]:
    if isinstance(raw, RelayStep):
        return raw.output, bool(raw.done), raw.next_member_id
    if isinstance(raw, Mapping) and (
            "done" in raw or "next_member_id" in raw) and "output" in raw:
        nxt = raw.get("next_member_id")
        return raw.get("output"), bool(raw.get("done")), \
            nxt if isinstance(nxt, str) else None
    return raw, False, None
