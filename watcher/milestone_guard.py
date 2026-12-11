"""Fail-closed guard for runner milestone (ledger) writes.

Problem this fixes
------------------
``runner_p2.py``'s ``on_submitted()`` recorded the boolean returned by
``ledger.mark_submitted()`` but did not abort when it was ``False``, so the
runner could go on to report later success stages (replied / done) even
though the submitted milestone was never durably written.  A failed
milestone write must abort advancement: the ledger is the recovery source
of truth, and reporting a stage the ledger does not hold breaks the
claimed_not_submitted -> submission_started -> submitted -> replied -> done
recovery semantics (in particular SUBMISSION_UNKNOWN handling).

Contract
--------
Wrap the three ledger callbacks in :class:`MilestoneGuard`.  Each guarded
call:

* invokes the underlying callback exactly once per phase (a repeat call for
  an already-succeeded phase is a no-op returning ``True`` and does not
  re-invoke the callback);
* returns ``True`` only if the callback returns exactly ``True``
  (fail-closed: ``False``, ``None`` or any other value is a failure -- fix
  the ledger to return a real bool rather than adapting around ``None``);
* on failure (non-``True`` return *or* exception) latches the guard into a
  failed state and raises :class:`MilestoneWriteFailed` carrying the failed
  ``phase`` and a snapshot of the phases that had already succeeded;
* after a failure, any further guarded call raises
  :class:`MilestoneWriteFailed` immediately *without* invoking its
  callback, so later stages cannot execute even if a caller catches the
  first exception and tries to continue.

Minimal integration into runner_p2 (three call sites)
-----------------------------------------------------
Construct one guard per task run, next to the ledger::

    guard = MilestoneGuard(
        mark_submitted=ledger.mark_submitted,
        mark_replied=ledger.mark_replied,
        finish=ledger.finish,
    )

1. ``on_submitted`` -- replace the record-but-continue pattern::

       # before: ok = ledger.mark_submitted(task_id); log(ok)  # fell through
       def on_submitted(task_id):
           guard.mark_submitted(task_id)   # raises MilestoneWriteFailed
           # only reached when the submitted milestone is durably written

2. replied stage -- same shape, no boolean to ignore::

       guard.mark_replied(task_id)         # raises on False / error

3. finish stage::

       guard.finish(task_id)               # raises on False / error
       report_done(task_id)                # success reporting only after this

Catch ``MilestoneWriteFailed`` once at the task-run boundary, log
``exc.phase`` and ``exc.succeeded_phases``, and stop advancing that task
(do not report the failed or any later stage as successful).  Recovery is
then driven by whatever the ledger actually holds: claimed_not_submitted
may be safely taken over / retried with the same dedup key, while a task
past the submission_started write-ahead with an unknown outcome stays
SUBMISSION_UNKNOWN and is never auto-resent.  Do not catch the exception
around an individual milestone and continue to the next stage -- the
latched guard will refuse those calls anyway, by design.
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional

__all__ = ["MilestoneGuard", "MilestoneWriteFailed", "PHASES"]

#: Guarded milestone phases, in runner stage order.
PHASES = ("submitted", "replied", "finish")


class MilestoneWriteFailed(Exception):
    """A milestone write failed; advancement must abort.

    Attributes:
        phase: the phase whose write failed (the root failure, also for
            later calls blocked by the latch).
        attempted_phase: the phase of the call that raised (equal to
            ``phase`` for the original failure).
        succeeded_phases: snapshot list of phases that succeeded before
            the failure, in completion order.
        cause: the underlying exception, if the callback raised; ``None``
            when the callback returned a non-``True`` value.
        returned: the non-``True`` value returned, when applicable.
    """

    def __init__(
        self,
        phase: str,
        succeeded_phases: List[str],
        *,
        attempted_phase: Optional[str] = None,
        cause: Optional[BaseException] = None,
        returned: Any = None,
    ) -> None:
        self.phase = phase
        self.attempted_phase = attempted_phase if attempted_phase is not None else phase
        self.succeeded_phases = list(succeeded_phases)
        self.cause = cause
        self.returned = returned
        if self.attempted_phase != phase:
            detail = (
                f"milestone {self.attempted_phase!r} blocked: earlier "
                f"milestone {phase!r} write failed"
            )
        elif cause is not None:
            detail = f"milestone {phase!r} write raised {cause!r}"
        else:
            detail = f"milestone {phase!r} write returned {returned!r}, not True"
        super().__init__(
            f"{detail}; succeeded_phases={self.succeeded_phases!r}; "
            "aborting advancement"
        )


class MilestoneGuard:
    """Wrap ledger milestone callbacks so any write failure aborts.

    Args:
        mark_submitted: callable returning ``True`` iff the submitted
            milestone was durably written.
        mark_replied: same, for the replied milestone.
        finish: same, for the finish/done milestone.
    """

    def __init__(
        self,
        mark_submitted: Callable[..., Any],
        mark_replied: Callable[..., Any],
        finish: Callable[..., Any],
    ) -> None:
        self._callbacks = {
            "submitted": mark_submitted,
            "replied": mark_replied,
            "finish": finish,
        }
        self._succeeded: List[str] = []
        self._failure: Optional[MilestoneWriteFailed] = None

    @property
    def succeeded_phases(self) -> List[str]:
        """Phases whose writes succeeded, in completion order (a copy)."""
        return list(self._succeeded)

    @property
    def failed_phase(self) -> Optional[str]:
        """The phase whose write failed, or ``None`` if none has."""
        return self._failure.phase if self._failure is not None else None

    def mark_submitted(self, *args: Any, **kwargs: Any) -> bool:
        return self._run("submitted", *args, **kwargs)

    def mark_replied(self, *args: Any, **kwargs: Any) -> bool:
        return self._run("replied", *args, **kwargs)

    def finish(self, *args: Any, **kwargs: Any) -> bool:
        return self._run("finish", *args, **kwargs)

    def _run(self, phase: str, *args: Any, **kwargs: Any) -> bool:
        if self._failure is not None:
            # Latched: later stages must not execute their callbacks even
            # if the caller swallowed the original exception.
            raise MilestoneWriteFailed(
                self._failure.phase,
                self._succeeded,
                attempted_phase=phase,
                cause=self._failure.cause,
                returned=self._failure.returned,
            )
        if phase in self._succeeded:
            return True  # already durably written; do not re-invoke
        try:
            result = self._callbacks[phase](*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - re-raised as guard failure
            failure = MilestoneWriteFailed(
                phase, self._succeeded, cause=exc
            )
            self._failure = failure
            raise failure from exc
        if result is not True:
            failure = MilestoneWriteFailed(
                phase, self._succeeded, returned=result
            )
            self._failure = failure
            raise failure
        self._succeeded.append(phase)
        return True
