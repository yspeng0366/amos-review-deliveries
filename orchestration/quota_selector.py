"""AMOS P1-B: quota/cooldown-aware account selection (Mock only).

Design contract (taskbook section 3, 2026-12-11):
- Pure in-memory policy over caller-supplied Mock/manual/public-API quota
  observations.  This module never reads credentials, never probes a
  provider, and never touches a real account.
- ``account_id`` is a non-credential identity label only.
- Missing quota is *unknown*, never unlimited.  Unknown/stale quota is
  excluded by default; opting in is explicit policy, still ranked last
  and still explained in the audit record.
- The primary account is fixed: it never joins automatic rotation.
  Automatic selection only considers disposable/worker accounts.  A task
  may be explicitly pinned (e.g. to the primary); a pinned task gets no
  fallback to another account.
- One running task per account (serial mutex), a global cross-account
  parallelism cap, and a started task never migrates to another account.
- ``submission_unknown`` (and unclassified errors) fail closed: no
  automatic account switch / resend until a human reconciles that the
  submission definitely did not happen.
- An ordinary retryable pre-submit failure (rate-limit / quota-exhausted /
  auth / forbidden / transient family) leaves the task in
  ``failed_retryable``: the *same* ``task_id`` may be re-selected onto a
  different account as the next attempt.  Task identity and the full
  attempt history (account, error class, times, selection/outcome reasons)
  are preserved and auditable; an account that already failed for this
  task is never re-selected for it.  ``completed``, ``submission_unknown``
  and terminal task-side failures never re-select or resend.
- Quota units must be comparable before any numeric comparison: with an
  explicit ``quota_unit`` only that unit is eligible; without one, a
  candidate pool spanning multiple known units is refused (caller must
  specify the unit to split the pool), and an unknown-unit account is
  never compared against a known unit.
- Every decision returns a reason chain covering *every* candidate, so a
  selection (or a refusal to select) is explainable and auditable.

Boundary semantics (all datetimes must be timezone-aware):
- Cooldown: active while ``now < cooldown_until``; at exactly
  ``cooldown_until`` the cooldown has expired.
- Quota reset: an observation taken before ``reset_at`` becomes stale at
  ``now >= reset_at`` (the window rolled over; the new remaining amount
  is unknown, not assumed replenished/unlimited).  A fresh observation
  at/after ``reset_at`` is known again.
- Staleness by age: stale when ``now - observed_at > stale_after``;
  exactly ``stale_after`` old is still fresh.
"""

from __future__ import annotations

import math
import re
import threading
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "AccountKind",
    "AttemptRecord",
    "AccountQuota",
    "AuditRecord",
    "CandidateEvaluation",
    "ErrorClass",
    "OutcomeAction",
    "OutcomeDecision",
    "QuotaSelector",
    "QuotaSource",
    "QuotaState",
    "SelectionResult",
    "SelectorPolicy",
]


class AccountKind(str, Enum):
    PRIMARY = "primary"        # fixed; never auto-rotated
    DISPOSABLE = "disposable"  # eligible for automatic selection
    WORKER = "worker"          # eligible for automatic selection


class QuotaState(str, Enum):
    KNOWN = "known"
    UNKNOWN = "unknown"  # missing remaining / unit / observation time
    STALE = "stale"      # observed, but too old or pre-reset


class QuotaSource(str, Enum):
    MOCK = "mock"
    MANUAL_ENTRY = "manual_entry"
    PUBLIC_API = "public_api"
    AUTHORIZED_SOURCE = "authorized_source"
    UNKNOWN = "unknown"


class ErrorClass(str, Enum):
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


class OutcomeAction(str, Enum):
    COMPLETED = "completed"
    RETRY_OTHER_ACCOUNT = "retry_other_account"
    ELIMINATE_AND_RETRY_OTHER = "eliminate_and_retry_other"
    FAIL_TASK = "fail_task"
    MANUAL_RECONCILE = "manual_reconcile"


# Credential-shaped identity labels are refused outright: account_id must be
# a plain label (e.g. "worker-3"), never a secret that could leak into audit.
_CREDENTIAL_SHAPED = re.compile(
    r"(?i)(^sk[-_]|^ghp_|^github_pat_|^xox[baprs]-|bearer\s|"
    r"(password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\s*[:=])"
)


def _require_aware(name: str, value: Optional[datetime]) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError(f"{name} must be timezone-aware")


def _require_finite_non_negative(name: str, value) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite number >= 0")


def _validate_quota_unit(value: Optional[str]) -> None:
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise ValueError("quota_unit must be a non-empty string or None")


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.astimezone(timezone.utc).isoformat() if value else None


@dataclass
class AccountQuota:
    """One account's quota observation.  No credential fields, by design."""

    provider: str
    account_id: str  # non-credential identity label
    kind: AccountKind
    remaining: Optional[float] = None       # None == unknown, NOT unlimited
    quota_unit: Optional[str] = None        # e.g. "requests", "tokens"
    reset_at: Optional[datetime] = None
    cooldown_until: Optional[datetime] = None
    last_success_at: Optional[datetime] = None
    last_error_class: ErrorClass = ErrorClass.NONE
    observed_at: Optional[datetime] = None
    source: QuotaSource = QuotaSource.MOCK
    confidence: float = 1.0                 # 0.0 .. 1.0
    eliminated: bool = False                # set by auth/forbidden failures
    eliminated_reason: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, AccountKind):
            raise TypeError("kind must be an AccountKind")
        if not isinstance(self.source, QuotaSource):
            raise TypeError("source must be a QuotaSource")
        if not isinstance(self.last_error_class, ErrorClass):
            raise TypeError("last_error_class must be an ErrorClass")
        _validate_quota_unit(self.quota_unit)
        if not self.provider or not self.provider.strip():
            raise ValueError("provider must be non-empty")
        if not self.account_id or not self.account_id.strip():
            raise ValueError("account_id must be non-empty")
        if _CREDENTIAL_SHAPED.search(self.account_id):
            raise ValueError("account_id must be a non-credential identity label")
        if self.remaining is not None:
            _require_finite_non_negative("remaining", self.remaining)
        if isinstance(self.confidence, bool) \
                or not isinstance(self.confidence, (int, float)) \
                or not math.isfinite(self.confidence) \
                or not (0.0 <= self.confidence <= 1.0):
            raise ValueError("confidence must be within [0, 1]")
        for name in ("reset_at", "cooldown_until", "last_success_at", "observed_at"):
            _require_aware(name, getattr(self, name))

    @property
    def key(self) -> Tuple[str, str]:
        return (self.provider, self.account_id)

    def quota_state(self, now: datetime, stale_after: timedelta) -> QuotaState:
        _require_aware("now", now)
        if self.remaining is None or not self.quota_unit or self.observed_at is None:
            return QuotaState.UNKNOWN
        if self.observed_at > now:
            return QuotaState.STALE  # future-dated observation: do not trust
        if self.reset_at is not None and self.observed_at < self.reset_at <= now:
            return QuotaState.STALE  # window reset since observation
        if now - self.observed_at > stale_after:
            return QuotaState.STALE
        return QuotaState.KNOWN

    def in_cooldown(self, now: datetime) -> bool:
        return self.cooldown_until is not None and now < self.cooldown_until


@dataclass(frozen=True)
class SelectorPolicy:
    max_parallel: int = 4
    stale_after: timedelta = timedelta(minutes=15)
    allow_unknown_quota: bool = False  # missing != unlimited; opt-in only
    allow_stale_quota: bool = False
    # Failure-class cooldown defaults (seconds); retry_after overrides.
    rate_limit_cooldown_s: float = 60.0
    transient_cooldown_s: float = 30.0
    unknown_error_cooldown_s: float = 120.0
    quota_exhausted_fallback_cooldown_s: float = 3600.0

    def __post_init__(self) -> None:
        if isinstance(self.max_parallel, bool) \
                or not isinstance(self.max_parallel, int) \
                or self.max_parallel < 1:
            raise ValueError("max_parallel must be an integer >= 1")
        if not isinstance(self.stale_after, timedelta) \
                or self.stale_after <= timedelta(0):
            raise ValueError("stale_after must be a positive timedelta")
        for name in ("rate_limit_cooldown_s", "transient_cooldown_s",
                     "unknown_error_cooldown_s",
                     "quota_exhausted_fallback_cooldown_s"):
            _require_finite_non_negative(name, getattr(self, name))


@dataclass(frozen=True)
class CandidateEvaluation:
    provider: str
    account_id: str
    kind: str
    eligible: bool
    quota_state: str
    remaining: Optional[float]
    quota_unit: Optional[str]
    reasons: Tuple[str, ...]  # machine-readable codes, in check order

    def to_dict(self) -> dict:
        return {
            "provider": self.provider,
            "account_id": self.account_id,
            "kind": self.kind,
            "eligible": self.eligible,
            "quota_state": self.quota_state,
            "remaining": self.remaining,
            "quota_unit": self.quota_unit,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class AttemptRecord:
    """One auditable attempt of a task; history is never overwritten."""

    attempt_no: int
    provider: str
    account_id: str
    started_at: datetime
    status: str  # running|completed|failed_retryable|failed_terminal|
    #              submission_unknown|reconciled_not_submitted
    error_class: str = ErrorClass.NONE.value
    outcome_at: Optional[datetime] = None
    selection_reasons: Tuple[str, ...] = ()
    outcome_reasons: Tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "attempt_no": self.attempt_no,
            "provider": self.provider,
            "account_id": self.account_id,
            "started_at": _iso(self.started_at),
            "status": self.status,
            "error_class": self.error_class,
            "outcome_at": _iso(self.outcome_at),
            "selection_reasons": list(self.selection_reasons),
            "outcome_reasons": list(self.outcome_reasons),
        }


@dataclass(frozen=True)
class SelectionResult:
    task_id: str
    selected_provider: Optional[str]
    selected_account_id: Optional[str]
    evaluated_at: datetime
    candidates: Tuple[CandidateEvaluation, ...]
    reason_chain: Tuple[str, ...]
    audit_id: str
    reserved: bool = False
    already_started: bool = False
    attempt_no: int = 1
    attempt_history: Tuple[AttemptRecord, ...] = ()

    @property
    def selected(self) -> bool:
        return self.selected_account_id is not None

    def to_audit_dict(self) -> dict:
        return {
            "audit_id": self.audit_id,
            "event": "selection",
            "task_id": self.task_id,
            "evaluated_at": _iso(self.evaluated_at),
            "selected_provider": self.selected_provider,
            "selected_account_id": self.selected_account_id,
            "reserved": self.reserved,
            "already_started": self.already_started,
            "attempt_no": self.attempt_no,
            "attempt_history": [a.to_dict() for a in self.attempt_history],
            "reason_chain": list(self.reason_chain),
            "candidates": [c.to_dict() for c in self.candidates],
        }


@dataclass(frozen=True)
class OutcomeDecision:
    task_id: str
    provider: str
    account_id: str
    error_class: str
    action: OutcomeAction
    may_switch_account: bool   # may a *new attempt* use another account?
    may_resend_task: bool      # may this task be submitted again at all?
    cooldown_until: Optional[datetime]
    eliminated: bool
    reasons: Tuple[str, ...]
    audit_id: str
    attempt_no: int = 1
    attempt_history: Tuple[AttemptRecord, ...] = ()

    def to_audit_dict(self) -> dict:
        return {
            "audit_id": self.audit_id,
            "event": "outcome",
            "task_id": self.task_id,
            "provider": self.provider,
            "account_id": self.account_id,
            "error_class": self.error_class,
            "action": self.action.value,
            "may_switch_account": self.may_switch_account,
            "may_resend_task": self.may_resend_task,
            "cooldown_until": _iso(self.cooldown_until),
            "eliminated": self.eliminated,
            "attempt_no": self.attempt_no,
            "attempt_history": [a.to_dict() for a in self.attempt_history],
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class AuditRecord:
    audit_id: str
    event: str
    at: datetime
    detail: dict


@dataclass
class _Attempt:
    attempt_no: int
    provider: str
    account_id: str
    started_at: datetime
    status: str = "running"
    error_class: str = ErrorClass.NONE.value
    outcome_at: Optional[datetime] = None
    selection_reasons: Tuple[str, ...] = ()
    outcome_reasons: Tuple[str, ...] = ()
    cost: float = 1.0
    quota_unit: Optional[str] = None

    def snapshot(self) -> AttemptRecord:
        return AttemptRecord(
            attempt_no=self.attempt_no, provider=self.provider,
            account_id=self.account_id, started_at=self.started_at,
            status=self.status, error_class=self.error_class,
            outcome_at=self.outcome_at,
            selection_reasons=self.selection_reasons,
            outcome_reasons=self.outcome_reasons,
        )


@dataclass
class _Assignment:
    """A task identity plus its full attempt history (never overwritten)."""

    task_id: str
    attempts: List[_Attempt]
    # running|completed|failed_retryable|failed_terminal|
    # submission_unknown|reconciled_not_submitted
    status: str = "running"

    @property
    def current(self) -> _Attempt:
        return self.attempts[-1]

    @property
    def provider(self) -> str:
        return self.current.provider

    @property
    def account_id(self) -> str:
        return self.current.account_id

    @property
    def cost(self) -> float:
        return self.current.cost

    def history(self) -> Tuple[AttemptRecord, ...]:
        return tuple(a.snapshot() for a in self.attempts)


class QuotaSelector:
    """Thread-safe Mock selector.  All state is in-memory."""

    def __init__(
        self,
        accounts: Iterable[AccountQuota],
        policy: Optional[SelectorPolicy] = None,
    ) -> None:
        self._policy = policy or SelectorPolicy()
        self._lock = threading.Lock()
        self._accounts: Dict[Tuple[str, str], AccountQuota] = {}
        for acct in accounts:
            if acct.key in self._accounts:
                raise ValueError(f"duplicate account {acct.key}")
            self._accounts[acct.key] = acct
        self._active_by_account: Dict[Tuple[str, str], str] = {}  # key -> task_id
        self._assignments: Dict[str, _Assignment] = {}
        self._audit: List[AuditRecord] = []

    # ------------------------------------------------------------------ #
    # Observation updates (Mock / manual / public-API data supplied by caller)
    # ------------------------------------------------------------------ #
    def update_quota(
        self,
        provider: str,
        account_id: str,
        *,
        remaining: Optional[float],
        quota_unit: Optional[str],
        reset_at: Optional[datetime],
        observed_at: datetime,
        source: QuotaSource = QuotaSource.MANUAL_ENTRY,
        confidence: float = 1.0,
    ) -> AccountQuota:
        with self._lock:
            acct = self._get(provider, account_id)
            updated = replace(
                acct,
                remaining=remaining,
                quota_unit=quota_unit,
                reset_at=reset_at,
                observed_at=observed_at,
                source=source,
                confidence=confidence,
            )  # replace re-runs __post_init__ validation
            # A fresh positive observation clears a quota-exhausted cooldown
            # that has already reached its reset boundary; an unexpired
            # rate-limit cooldown is left alone.
            if (
                updated.remaining is not None
                and updated.remaining > 0
                and acct.last_error_class is ErrorClass.QUOTA_EXHAUSTED
                and (acct.reset_at is None or observed_at >= acct.reset_at)
            ):
                updated = replace(
                    updated, cooldown_until=None, last_error_class=ErrorClass.NONE
                )
            self._accounts[acct.key] = updated
            return updated

    def account_snapshot(self, provider: str, account_id: str) -> AccountQuota:
        with self._lock:
            return replace(self._get(provider, account_id))

    def active_count(self) -> int:
        with self._lock:
            return len(self._active_by_account)

    def audit_log(self) -> List[dict]:
        with self._lock:
            return [dict(r.detail) for r in self._audit]

    # ------------------------------------------------------------------ #
    # Selection
    # ------------------------------------------------------------------ #
    def peek_select(
        self,
        task_id: str,
        *,
        now: datetime,
        cost: float = 1.0,
        provider: Optional[str] = None,
        quota_unit: Optional[str] = None,
        pinned_account_id: Optional[str] = None,
        pinned_provider: Optional[str] = None,
    ) -> SelectionResult:
        """Explainable selection without reserving the account."""
        return self._select(
            task_id, now=now, cost=cost, provider=provider,
            quota_unit=quota_unit, pinned_account_id=pinned_account_id,
            pinned_provider=pinned_provider, reserve=False,
        )

    def select_and_reserve(
        self,
        task_id: str,
        *,
        now: datetime,
        cost: float = 1.0,
        provider: Optional[str] = None,
        quota_unit: Optional[str] = None,
        pinned_account_id: Optional[str] = None,
        pinned_provider: Optional[str] = None,
    ) -> SelectionResult:
        """Atomically select + reserve (per-account mutex, global cap).

        Re-calling with a running/completed/submission_unknown ``task_id``
        returns the original assignment: such a task never migrates or
        resends.  After an ordinary retryable pre-submit failure (or a
        confirmed-not-submitted reconciliation) the same ``task_id``
        re-selects as the next attempt, preserving attempt history.
        """
        return self._select(
            task_id, now=now, cost=cost, provider=provider,
            quota_unit=quota_unit, pinned_account_id=pinned_account_id,
            pinned_provider=pinned_provider, reserve=True,
        )

    def _select(self, task_id, *, now, cost, provider, quota_unit,
                pinned_account_id, pinned_provider, reserve) -> SelectionResult:
        _require_aware("now", now)
        if not task_id:
            raise ValueError("task_id must be non-empty")
        if isinstance(cost, bool) or not isinstance(cost, (int, float)) \
                or not math.isfinite(cost) or cost <= 0:
            raise ValueError("cost must be a finite number > 0")
        _validate_quota_unit(quota_unit)
        if pinned_account_id is not None and pinned_provider is None and provider is None:
            # Pinned identity must be unambiguous across providers.
            matches = [k for k in self._accounts if k[1] == pinned_account_id]
            if len(matches) != 1:
                raise ValueError(
                    "pinned_account_id is ambiguous/absent; pass pinned_provider"
                )
            pinned_provider = matches[0][0]

        with self._lock:
            existing = self._assignments.get(task_id)
            retryable = existing is not None and existing.status in (
                "failed_retryable", "reconciled_not_submitted")
            if existing is not None and not retryable:
                # Running / completed / submission_unknown / terminal task:
                # no migration, no re-selection, no resend through this path.
                result = SelectionResult(
                    task_id=task_id,
                    selected_provider=existing.provider,
                    selected_account_id=existing.account_id,
                    evaluated_at=now,
                    candidates=(),
                    reason_chain=(
                        f"task_already_started_on:{existing.provider}/{existing.account_id}",
                        f"assignment_status:{existing.status}",
                        "no_migration_no_reselect",
                    ),
                    audit_id=uuid.uuid4().hex,
                    reserved=existing.status == "running",
                    already_started=True,
                    attempt_no=len(existing.attempts),
                    attempt_history=existing.history(),
                )
                self._record(result.audit_id, "selection", now, result.to_audit_dict())
                return result

            next_attempt_no = len(existing.attempts) + 1 if existing else 1
            # Accounts that already failed retryably for this task are never
            # re-selected for it, even if their cooldown has since expired
            # (or was zero): a retry attempt must switch account.
            previous_failed = {}
            if existing is not None:
                for att in existing.attempts:
                    if att.status == "failed_retryable":
                        previous_failed[(att.provider, att.account_id)] = att

            cap_reached = len(self._active_by_account) >= self._policy.max_parallel

            # Pass 1: every reason except quota-unit comparability / cost,
            # which need the whole candidate pool (see pass 2).
            entries = []  # (acct, state, reasons list)
            for acct in sorted(self._accounts.values(), key=lambda a: a.key):
                reasons: List[str] = []
                state = acct.quota_state(now, self._policy.stale_after)
                pinned = pinned_account_id is not None
                is_pinned_target = pinned and acct.key == (pinned_provider, pinned_account_id)

                if pinned and not is_pinned_target:
                    reasons.append("not_pinned_target:no_fallback")
                if not pinned and acct.kind is AccountKind.PRIMARY:
                    reasons.append("primary_fixed:excluded_from_auto_rotation")
                if provider is not None and acct.provider != provider:
                    reasons.append(f"provider_mismatch:want={provider}")
                if acct.eliminated:
                    reasons.append(f"eliminated:{acct.eliminated_reason or 'unspecified'}")
                if acct.key in self._active_by_account:
                    reasons.append(
                        f"account_busy:serial_mutex_held_by={self._active_by_account[acct.key]}"
                    )
                if acct.in_cooldown(now):
                    reasons.append(f"cooldown_active:until={_iso(acct.cooldown_until)}")
                if acct.key in previous_failed:
                    prev = previous_failed[acct.key]
                    reasons.append(
                        f"previous_attempt_excluded:attempt={prev.attempt_no}"
                        f",error_class={prev.error_class}"
                    )
                if state is QuotaState.UNKNOWN:
                    reasons.append("quota_unknown:missing_is_not_unlimited")
                    if not self._policy.allow_unknown_quota:
                        reasons.append("quota_unknown:excluded_by_policy")
                elif state is QuotaState.STALE:
                    reasons.append("quota_stale:observation_not_current")
                    if not self._policy.allow_stale_quota:
                        reasons.append("quota_stale:excluded_by_policy")
                if cap_reached and reserve:
                    reasons.append(
                        f"parallel_cap_reached:{len(self._active_by_account)}"
                        f"/{self._policy.max_parallel}"
                    )
                entries.append((acct, state, reasons))

            def _blocking(reasons: List[str]) -> List[str]:
                return [
                    r for r in reasons
                    if not r.endswith(":missing_is_not_unlimited")
                    and not r.endswith(":observation_not_current")
                ]

            # Pass 2: quota-unit comparability.  Numeric comparison (cost
            # check + remaining ranking) only ever happens within one unit.
            # - explicit quota_unit: only that unit is comparable;
            # - omitted: the numeric pool must span a single known unit,
            #   otherwise selection is refused (caller splits by unit);
            # - unknown unit never compares against a known unit, even
            #   under allow_unknown_quota.
            numeric_pool = [
                e for e in entries if not _blocking(e[2]) and (
                    e[1] is QuotaState.KNOWN
                    or (e[1] is QuotaState.STALE and self._policy.allow_stale_quota))
            ]
            unknown_pool = [
                e for e in entries if not _blocking(e[2])
                and e[1] is QuotaState.UNKNOWN and self._policy.allow_unknown_quota
            ]
            mixed_units: Optional[List[str]] = None
            if quota_unit is not None:
                target_unit: Optional[str] = quota_unit
            else:
                numeric_units = sorted({e[0].quota_unit for e in numeric_pool
                                        if e[0].quota_unit})
                if len(numeric_units) > 1:
                    mixed_units = numeric_units
                    target_unit = None
                elif numeric_units:
                    target_unit = numeric_units[0]
                else:
                    unknown_units = sorted({e[0].quota_unit for e in unknown_pool
                                            if e[0].quota_unit})
                    if len(unknown_units) > 1:
                        mixed_units = unknown_units
                        target_unit = None
                    elif unknown_units:
                        target_unit = unknown_units[0]
                    else:
                        target_unit = None  # all unknown-unit (or empty pool)

            evaluations: List[CandidateEvaluation] = []
            eligible: List[AccountQuota] = []
            for acct, state, reasons in entries:
                was_unblocked = not _blocking(reasons)
                if mixed_units is not None:
                    if was_unblocked and acct.quota_unit:
                        reasons.append(
                            f"quota_unit_mixed:units={','.join(mixed_units)}"
                            ",specify_quota_unit"
                        )
                    elif was_unblocked:
                        reasons.append(
                            "quota_unit_unknown:not_comparable_with_mixed_units"
                            f"={','.join(mixed_units)}"
                        )
                elif target_unit is not None:
                    if acct.quota_unit is None:
                        reasons.append(
                            "quota_unit_unknown:not_comparable_with_known_unit"
                            f"={target_unit}"
                        )
                    elif acct.quota_unit != target_unit:
                        reasons.append(
                            f"quota_unit_mismatch:want={target_unit}"
                            f",have={acct.quota_unit}"
                        )
                # Cost is only meaningful within the comparable unit.
                if (mixed_units is None and state is QuotaState.KNOWN
                        and acct.quota_unit == target_unit
                        and acct.remaining is not None
                        and acct.remaining < cost):
                    reasons.append(
                        f"quota_insufficient:remaining={acct.remaining},cost={cost}"
                    )
                is_eligible = not _blocking(reasons)
                if is_eligible:
                    reasons.append("eligible")
                    eligible.append(acct)
                evaluations.append(CandidateEvaluation(
                    provider=acct.provider,
                    account_id=acct.account_id,
                    kind=acct.kind.value,
                    eligible=is_eligible,
                    quota_state=state.value,
                    remaining=acct.remaining,
                    quota_unit=acct.quota_unit,
                    reasons=tuple(reasons),
                ))

            # Ranking: known quota before unknown/stale opt-ins; earliest
            # reset first (burn expiring quota), then most remaining, then
            # highest confidence, then identity for determinism.  Remaining
            # only ranks numeric candidates in the comparable unit; an
            # unknown-unit/unknown-quota remaining never drives ranking.
            def rank(a: AccountQuota):
                state = a.quota_state(now, self._policy.stale_after)
                numeric = (mixed_units is None
                           and a.quota_unit == target_unit
                           and state in (QuotaState.KNOWN, QuotaState.STALE)
                           and a.remaining is not None)
                return (
                    0 if state is QuotaState.KNOWN else 1,
                    a.reset_at is None,
                    a.reset_at or datetime.max.replace(tzinfo=timezone.utc),
                    -(a.remaining if numeric else -1.0),
                    -a.confidence,
                    a.provider,
                    a.account_id,
                )

            eligible.sort(key=rank)
            chain: List[str] = [
                f"policy:max_parallel={self._policy.max_parallel},"
                f"allow_unknown={self._policy.allow_unknown_quota},"
                f"allow_stale={self._policy.allow_stale_quota},cost={cost}",
                f"quota_unit:{target_unit if target_unit else 'unknown'}"
                + (":explicit" if quota_unit is not None else ":inferred_single_unit"
                   if target_unit else ":none_comparable"),
            ]
            if existing is not None:
                chain.append(
                    f"retry_attempt:{next_attempt_no}"
                    f":previous_attempts={len(existing.attempts)}"
                    f",previous_status={existing.status}"
                )
                for att in existing.attempts:
                    chain.append(
                        f"previous_attempt:{att.attempt_no}"
                        f":{att.provider}/{att.account_id}"
                        f",status={att.status},error_class={att.error_class}"
                    )
            if pinned_account_id is not None:
                chain.append(f"pinned:{pinned_provider}/{pinned_account_id}:no_fallback")
            else:
                chain.append("auto_rotation:disposable_and_worker_only")

            chosen: Optional[AccountQuota] = eligible[0] if eligible else None
            if chosen is not None:
                chain.append(
                    f"selected:{chosen.provider}/{chosen.account_id}"
                    f":quota_state={chosen.quota_state(now, self._policy.stale_after).value}"
                    f",remaining={chosen.remaining}{chosen.quota_unit or ''}"
                    f",reset_at={_iso(chosen.reset_at)},confidence={chosen.confidence}"
                    f",source={chosen.source.value}"
                )
                chain.append(
                    "ranking:known_first,earliest_reset,most_remaining,"
                    "highest_confidence,identity_tiebreak"
                )
                for other in eligible[1:]:
                    chain.append(f"eligible_not_chosen:{other.provider}/{other.account_id}")
            else:
                chain.append("selected:none")
                if mixed_units is not None:
                    chain.append(
                        f"blocked_by:mixed_quota_units:units={','.join(mixed_units)}"
                    )
                if cap_reached and reserve:
                    chain.append("blocked_by:parallel_cap")
                chain.append("no_eligible_candidate:see_candidate_reasons")

            reserved = False
            if chosen is not None and reserve:
                chain.append(f"reserved:{chosen.provider}/{chosen.account_id}:serial_mutex_acquired")
                attempt = _Attempt(
                    attempt_no=next_attempt_no, provider=chosen.provider,
                    account_id=chosen.account_id, started_at=now,
                    selection_reasons=tuple(chain),
                    cost=cost, quota_unit=target_unit or chosen.quota_unit,
                )
                self._active_by_account[chosen.key] = task_id
                if existing is not None:
                    existing.attempts.append(attempt)
                    existing.status = "running"
                else:
                    existing = _Assignment(task_id=task_id, attempts=[attempt])
                    self._assignments[task_id] = existing
                reserved = True

            result = SelectionResult(
                task_id=task_id,
                selected_provider=chosen.provider if chosen else None,
                selected_account_id=chosen.account_id if chosen else None,
                evaluated_at=now,
                candidates=tuple(evaluations),
                reason_chain=tuple(chain),
                audit_id=uuid.uuid4().hex,
                reserved=reserved,
                attempt_no=next_attempt_no,
                attempt_history=existing.history() if existing else (),
            )
            self._record(result.audit_id, "selection", now, result.to_audit_dict())
            return result

    # ------------------------------------------------------------------ #
    # Outcomes: failure classification drives cooldown / elimination / switch
    # ------------------------------------------------------------------ #
    def record_outcome(
        self,
        task_id: str,
        *,
        error_class: ErrorClass = ErrorClass.NONE,
        now: datetime,
        retry_after_s: Optional[float] = None,
    ) -> OutcomeDecision:
        _require_aware("now", now)
        if not isinstance(error_class, ErrorClass):
            raise TypeError("error_class must be an ErrorClass")
        if retry_after_s is not None:
            _require_finite_non_negative("retry_after_s", retry_after_s)
        with self._lock:
            assignment = self._assignments.get(task_id)
            if assignment is None:
                raise KeyError(f"unknown task_id {task_id!r}: nothing was reserved")
            if assignment.status != "running":
                raise ValueError(
                    f"task {task_id!r} already terminal ({assignment.status}); "
                    "reconcile submission_unknown explicitly"
                )
            acct = self._get(assignment.provider, assignment.account_id)
            p = self._policy
            reasons: List[str] = [f"error_class:{error_class.value}"]
            cooldown_until: Optional[datetime] = acct.cooldown_until
            eliminated = acct.eliminated
            eliminated_reason = acct.eliminated_reason
            remaining = acct.remaining
            observed_at = acct.observed_at
            last_success_at = acct.last_success_at
            release = True

            if error_class is ErrorClass.NONE:
                action = OutcomeAction.COMPLETED
                may_switch = may_resend = False
                assignment.status = "completed"
                last_success_at = now
                cooldown_until = None
                if remaining is not None:
                    remaining = max(0.0, remaining - assignment.cost)
                    reasons.append(
                        f"quota_decremented_by_cost:{assignment.cost}->remaining={remaining}"
                    )
                reasons.append("success:last_success_at_updated,cooldown_cleared")
            elif error_class is ErrorClass.RATE_LIMITED:
                action = OutcomeAction.RETRY_OTHER_ACCOUNT
                may_switch = may_resend = True
                secs = retry_after_s if retry_after_s is not None else p.rate_limit_cooldown_s
                cooldown_until = now + timedelta(seconds=secs)
                assignment.status = "failed_retryable"
                reasons.append(f"cooldown:{secs}s:rejected_before_submission")
            elif error_class is ErrorClass.QUOTA_EXHAUSTED:
                action = OutcomeAction.RETRY_OTHER_ACCOUNT
                may_switch = may_resend = True
                remaining = 0.0
                observed_at = now
                if acct.reset_at is not None and acct.reset_at > now:
                    cooldown_until = acct.reset_at
                    reasons.append(f"cooldown_until_reset:{_iso(acct.reset_at)}")
                else:
                    secs = (retry_after_s if retry_after_s is not None
                            else p.quota_exhausted_fallback_cooldown_s)
                    cooldown_until = now + timedelta(seconds=secs)
                    reasons.append(f"cooldown:{secs}s:no_future_reset_known")
                assignment.status = "failed_retryable"
                reasons.append("remaining_set_to_zero:observed_now")
            elif error_class in (ErrorClass.AUTH_FAILED, ErrorClass.FORBIDDEN):
                action = OutcomeAction.ELIMINATE_AND_RETRY_OTHER
                may_switch = may_resend = True
                eliminated = True
                eliminated_reason = error_class.value
                assignment.status = "failed_retryable"
                reasons.append("account_eliminated:until_manual_reinstatement")
            elif error_class in (
                ErrorClass.TRANSIENT,
                ErrorClass.PROVIDER_UNAVAILABLE,
                ErrorClass.NETWORK_PRE_SUBMIT,
                ErrorClass.TIMEOUT_PRE_SUBMIT,
            ):
                action = OutcomeAction.RETRY_OTHER_ACCOUNT
                may_switch = may_resend = True
                secs = retry_after_s if retry_after_s is not None else p.transient_cooldown_s
                cooldown_until = now + timedelta(seconds=secs)
                assignment.status = "failed_retryable"
                reasons.append(f"cooldown:{secs}s:failure_asserted_pre_submission")
            elif error_class is ErrorClass.INVALID_REQUEST:
                action = OutcomeAction.FAIL_TASK
                may_switch = may_resend = False
                assignment.status = "failed_terminal"
                reasons.append("task_side_error:no_account_cooldown,no_retry_elsewhere")
            elif error_class in (ErrorClass.SUBMISSION_UNKNOWN, ErrorClass.UNKNOWN_ERROR):
                # Fail closed: the submission may already have happened.
                # Switching accounts and resending could duplicate it.
                action = OutcomeAction.MANUAL_RECONCILE
                may_switch = may_resend = False
                assignment.status = "submission_unknown"
                release = False  # keep serial mutex + cap slot until reconciled
                if error_class is ErrorClass.UNKNOWN_ERROR:
                    cooldown_until = now + timedelta(seconds=p.unknown_error_cooldown_s)
                    reasons.append(
                        f"cooldown:{p.unknown_error_cooldown_s}s:unclassified_fails_closed"
                    )
                reasons.append(
                    "submission_may_have_happened:no_switch_no_resend_until_reconciled"
                )
            else:  # pragma: no cover - Enum exhaustiveness guard
                raise ValueError(f"unhandled error_class {error_class}")

            self._accounts[acct.key] = replace(
                acct,
                remaining=remaining,
                observed_at=observed_at,
                cooldown_until=cooldown_until,
                last_success_at=last_success_at,
                last_error_class=error_class,
                eliminated=eliminated,
                eliminated_reason=eliminated_reason,
            )
            if release and self._active_by_account.get(acct.key) == task_id:
                del self._active_by_account[acct.key]
                reasons.append("serial_mutex_released")
            reasons.append(f"attempt:{len(assignment.attempts)}")
            attempt = assignment.current
            attempt.status = assignment.status
            attempt.error_class = error_class.value
            attempt.outcome_at = now
            attempt.outcome_reasons = tuple(reasons)

            decision = OutcomeDecision(
                task_id=task_id,
                provider=acct.provider,
                account_id=acct.account_id,
                error_class=error_class.value,
                action=action,
                may_switch_account=may_switch,
                may_resend_task=may_resend,
                cooldown_until=cooldown_until,
                eliminated=eliminated,
                reasons=tuple(reasons),
                audit_id=uuid.uuid4().hex,
                attempt_no=len(assignment.attempts),
                attempt_history=assignment.history(),
            )
            self._record(decision.audit_id, "outcome", now, decision.to_audit_dict())
            return decision

    def task_attempt_history(self, task_id: str) -> Tuple[AttemptRecord, ...]:
        """Full auditable attempt history for a task (never overwritten)."""
        with self._lock:
            assignment = self._assignments.get(task_id)
            if assignment is None:
                raise KeyError(f"unknown task_id {task_id!r}")
            return assignment.history()

    def reconcile_submission_unknown(
        self, task_id: str, *, confirmed_not_submitted: bool, now: datetime
    ) -> OutcomeDecision:
        """Human reconciliation of a submission_unknown task.

        Only ``confirmed_not_submitted=True`` unlocks re-selection (a new
        attempt may then pick any eligible account).  Otherwise the task is
        treated as submitted/terminal and can never be resent via selection.
        """
        _require_aware("now", now)
        with self._lock:
            assignment = self._assignments.get(task_id)
            if assignment is None or assignment.status != "submission_unknown":
                raise ValueError(f"task {task_id!r} is not in submission_unknown")
            acct = self._get(assignment.provider, assignment.account_id)
            if self._active_by_account.get(acct.key) == task_id:
                del self._active_by_account[acct.key]
            if confirmed_not_submitted:
                assignment.status = "reconciled_not_submitted"
                action = OutcomeAction.RETRY_OTHER_ACCOUNT
                may_switch = may_resend = True
                reasons = (
                    "reconciled:confirmed_not_submitted",
                    "reselection_unlocked:serial_mutex_released",
                )
            else:
                assignment.status = "completed"
                action = OutcomeAction.COMPLETED
                may_switch = may_resend = False
                reasons = (
                    "reconciled:submitted_or_unproven",
                    "terminal:no_resend",
                )
            attempt = assignment.current
            attempt.status = assignment.status
            attempt.outcome_reasons = attempt.outcome_reasons + reasons
            decision = OutcomeDecision(
                task_id=task_id, provider=acct.provider, account_id=acct.account_id,
                error_class=ErrorClass.SUBMISSION_UNKNOWN.value, action=action,
                may_switch_account=may_switch, may_resend_task=may_resend,
                cooldown_until=acct.cooldown_until, eliminated=acct.eliminated,
                reasons=reasons, audit_id=uuid.uuid4().hex,
                attempt_no=len(assignment.attempts),
                attempt_history=assignment.history(),
            )
            self._record(decision.audit_id, "outcome", now, decision.to_audit_dict())
            return decision

    def reinstate(self, provider: str, account_id: str) -> None:
        """Manual reinstatement of an eliminated account (operator action)."""
        with self._lock:
            acct = self._get(provider, account_id)
            self._accounts[acct.key] = replace(
                acct, eliminated=False, eliminated_reason=None,
                last_error_class=ErrorClass.NONE,
            )

    # ------------------------------------------------------------------ #
    def _get(self, provider: str, account_id: str) -> AccountQuota:
        try:
            return self._accounts[(provider, account_id)]
        except KeyError:
            raise KeyError(f"unknown account {provider}/{account_id}") from None

    def _record(self, audit_id: str, event: str, at: datetime, detail: dict) -> None:
        self._audit.append(AuditRecord(audit_id=audit_id, event=event, at=at, detail=detail))
