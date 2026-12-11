"""Short network-outage recovery drill: fault-injection model (in-memory).

This models the runner stage semantics

    claimed_not_submitted -> submission_started (write-ahead, before click)
        -> submitted -> replied -> done

plus the two recovery rules that decide safety after an outage:

* ``claimed_not_submitted`` (nothing submitted yet) may be safely taken
  over / retried with the same dedup key -- exactly one submission results.
* Once ``submission_started`` is written and the outcome is unknown
  (response lost / outage mid-submit) the task is ``submission_unknown``
  and must NEVER be auto-resent; recovery leaves the dispatch count
  unchanged and waits for out-of-band reconciliation.

Four drill scenarios inject a :class:`FakeNetwork` outage at different
points and assert the recovered end state (no task lost, no duplicate
submission/commit):

a) outage during discovery poll -> no claim, no dispatch; after recovery
   exactly one dispatch.
b) outage after claim, before submit (dispatch fails pre-submit, i.e.
   before the submission_started write-ahead) -> not submitted, not done;
   after recovery, retry with the same dedup key -> exactly one submitted.
c) response lost after submit (submission_started written, outcome
   unknown) -> ``submission_unknown``; after recovery, never resent
   (dispatch count unchanged).
d) outage during readback fetch -> pointer stays ``replied``, not
   committed; after recovery exactly one commit.

Each scenario returns a structured drill record::

    {
      "scenario": "a_discovery_poll_outage",
      "fault_at": "<iso8601 utc>", "recovered_at": "<iso8601 utc>",
      "dispatch_count": 1,          # actual submissions dispatched
      "final_state": "submitted",
      "assertions": [{"name": ..., "passed": bool, "detail": ...}, ...],
      "assertions_all_passed": true,
      "details": {... scenario-specific evidence ...},
    }

Run ``python3 drill_network_sim.py`` to execute all four scenarios and
print the JSON summary.  Exit code is non-zero if any assertion fails.

Real-drill operating scope (when this is run against the real runner)
---------------------------------------------------------------------
Inject the outage ONLY into the runner's own connectivity -- e.g.
temporarily block the watcher's GitHub API egress, or stop the poller's
network access -- for the fault window, then restore it and keep the same
record format above as evidence.  Do NOT touch AMOS production containers,
do NOT stop/restart production services, and do NOT inject or handle any
keys/secrets for the drill.  Scenario (c) in a real drill means observing
that the recovered runner does not resend a SUBMISSION_UNKNOWN task; it
must not be "helped" by manually resubmitting.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

__all__ = [
    "FakeNetwork",
    "InMemoryLedger",
    "NetworkUnavailable",
    "RunnerSim",
    "run_all_scenarios",
    "main",
]

# Stage names (mirror the real ledger semantics).
CLAIMED_NOT_SUBMITTED = "claimed_not_submitted"
SUBMISSION_STARTED = "submission_started"
SUBMITTED = "submitted"
REPLIED = "replied"
DONE = "done"
SUBMISSION_UNKNOWN = "submission_unknown"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class NetworkUnavailable(Exception):
    """Raised by FakeNetwork-gated operations while the network is down."""

    def __init__(self, operation: str) -> None:
        self.operation = operation
        super().__init__(f"network unavailable during {operation}")


class FakeNetwork:
    """Switchable network.  ``ensure(op)`` raises while down.

    ``lose_response_after_submit`` models scenario (c): the submission
    reaches the far side but the response is lost, so the runner cannot
    know the outcome.
    """

    def __init__(self) -> None:
        self.up = True
        self.lose_response_after_submit = False

    def go_down(self) -> None:
        self.up = False

    def recover(self) -> None:
        self.up = True
        self.lose_response_after_submit = False

    def ensure(self, operation: str) -> None:
        if not self.up:
            raise NetworkUnavailable(operation)


class InMemoryLedger:
    """In-memory mirror of the milestone ledger semantics.

    Milestone writes return ``True`` (the contract MilestoneGuard relies
    on) and are idempotent per task: re-marking an already-reached stage
    does not double-count submissions or commits.
    """

    def __init__(self) -> None:
        self._tasks: Dict[str, Dict[str, Any]] = {}

    def claim(self, task_id: str, dedup_key: str) -> Dict[str, Any]:
        existing = self._tasks.get(task_id)
        if existing is not None:
            assert existing["dedup_key"] == dedup_key, "dedup key changed"
            return existing
        record = {
            "task_id": task_id,
            "dedup_key": dedup_key,
            "state": CLAIMED_NOT_SUBMITTED,
            "submitted_count": 0,
            "commit_count": 0,
        }
        self._tasks[task_id] = record
        return record

    def get(self, task_id: str) -> Optional[Dict[str, Any]]:
        record = self._tasks.get(task_id)
        return dict(record) if record is not None else None

    def state(self, task_id: str) -> Optional[str]:
        record = self._tasks.get(task_id)
        return record["state"] if record is not None else None

    def _set_state(self, task_id: str, state: str) -> bool:
        self._tasks[task_id]["state"] = state
        return True

    def mark_submission_started(self, task_id: str) -> bool:
        return self._set_state(task_id, SUBMISSION_STARTED)

    def mark_submitted(self, task_id: str) -> bool:
        record = self._tasks[task_id]
        if record["submitted_count"] == 0:
            record["submitted_count"] = 1
        return self._set_state(task_id, SUBMITTED)

    def mark_submission_unknown(self, task_id: str) -> bool:
        return self._set_state(task_id, SUBMISSION_UNKNOWN)

    def mark_replied(self, task_id: str) -> bool:
        return self._set_state(task_id, REPLIED)

    def finish(self, task_id: str) -> bool:
        record = self._tasks[task_id]
        if record["commit_count"] == 0:
            record["commit_count"] = 1
        return self._set_state(task_id, DONE)


class RunnerSim:
    """Minimal runner: discover/claim -> dispatch -> replied -> readback/commit.

    ``dispatch_count`` counts actual submissions dispatched (past the
    submission_started write-ahead).  A pre-submit network failure is
    counted separately in ``dispatch_attempts`` and is safe to retry.
    ``server_submitted_count`` counts submissions that reached the far
    side, including one whose response was lost (scenario c).
    """

    def __init__(self) -> None:
        self.network = FakeNetwork()
        self.ledger = InMemoryLedger()
        self.dispatch_count = 0
        self.dispatch_attempts = 0
        self.server_submitted_count = 0

    def discover_and_claim(self, task_id: str, dedup_key: str) -> Dict[str, Any]:
        """Source fetch + claim.  Raises NetworkUnavailable while down,
        leaving no claim behind."""
        self.network.ensure("source_fetch")
        return self.ledger.claim(task_id, dedup_key)

    def dispatch(self, task_id: str) -> str:
        """Submit a claimed task exactly once; returns resulting state.

        * Already submitted/replied/done/submission_unknown: no-op, never
          resent (returns current state).
        * Network down pre-submit (before write-ahead): raises
          NetworkUnavailable, state stays claimed_not_submitted, safe to
          retry with the same dedup key.
        * Response lost after submit: state becomes submission_unknown
          and NetworkUnavailable is raised; never auto-resent afterwards.
        """
        state = self.ledger.state(task_id)
        if state in (SUBMITTED, REPLIED, DONE, SUBMISSION_UNKNOWN):
            return state  # never resend
        assert state == CLAIMED_NOT_SUBMITTED, f"dispatch from {state!r}"
        self.dispatch_attempts += 1
        # Pre-submit gate: failing here is definitively "not submitted".
        self.network.ensure("dispatch")
        # Write-ahead before the click/submit itself.
        self.ledger.mark_submission_started(task_id)
        self.dispatch_count += 1
        self.server_submitted_count += 1  # submission reaches far side
        if self.network.lose_response_after_submit:
            self.ledger.mark_submission_unknown(task_id)
            raise NetworkUnavailable("dispatch_response")
        self.ledger.mark_submitted(task_id)
        return SUBMITTED

    def mark_replied(self, task_id: str) -> str:
        assert self.ledger.state(task_id) == SUBMITTED
        self.ledger.mark_replied(task_id)
        return REPLIED

    def readback_and_commit(self, task_id: str) -> str:
        """Readback fetch, then commit (finish).  While the network is
        down the fetch raises and the pointer stays replied, uncommitted.
        Committing is idempotent: exactly one commit is counted."""
        state = self.ledger.state(task_id)
        if state == DONE:
            return DONE
        assert state == REPLIED, f"readback from {state!r}"
        self.network.ensure("readback_fetch")
        self.ledger.finish(task_id)
        return DONE


class _Assertions:
    def __init__(self) -> None:
        self.items: List[Dict[str, Any]] = []

    def check(self, name: str, passed: bool, detail: Any = None) -> None:
        self.items.append(
            {"name": name, "passed": bool(passed), "detail": detail}
        )

    @property
    def all_passed(self) -> bool:
        return all(item["passed"] for item in self.items)


def _record(
    scenario: str,
    fault_at: str,
    recovered_at: str,
    runner: RunnerSim,
    task_id: str,
    assertions: _Assertions,
    details: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "scenario": scenario,
        "fault_at": fault_at,
        "recovered_at": recovered_at,
        "dispatch_count": runner.dispatch_count,
        "final_state": runner.ledger.state(task_id),
        "assertions": assertions.items,
        "assertions_all_passed": assertions.all_passed,
        "details": details,
    }


def _expect_network_failure(fn: Callable[[], Any]) -> bool:
    try:
        fn()
    except NetworkUnavailable:
        return True
    return False


def scenario_a_discovery_poll_outage() -> Dict[str, Any]:
    runner = RunnerSim()
    task_id, dedup_key = "task-a", "dedup-a"
    checks = _Assertions()

    fault_at = _now()
    runner.network.go_down()
    poll_failed = _expect_network_failure(
        lambda: runner.discover_and_claim(task_id, dedup_key)
    )
    claimed_during_outage = runner.ledger.get(task_id) is not None
    dispatch_during_outage = runner.dispatch_count
    checks.check("poll_raises_network_unavailable", poll_failed)
    checks.check("no_claim_during_outage", not claimed_during_outage)
    checks.check("no_dispatch_during_outage", dispatch_during_outage == 0)

    runner.network.recover()
    recovered_at = _now()
    runner.discover_and_claim(task_id, dedup_key)
    runner.dispatch(task_id)
    checks.check("exactly_one_dispatch_after_recovery",
                 runner.dispatch_count == 1, runner.dispatch_count)
    checks.check("final_state_submitted",
                 runner.ledger.state(task_id) == SUBMITTED)
    checks.check("submitted_count_exactly_one",
                 runner.ledger.get(task_id)["submitted_count"] == 1)

    return _record(
        "a_discovery_poll_outage", fault_at, recovered_at, runner, task_id,
        checks,
        {
            "claimed_during_outage": claimed_during_outage,
            "dispatch_during_outage": dispatch_during_outage,
            "dedup_key": dedup_key,
        },
    )


def scenario_b_claimed_pre_submit_outage() -> Dict[str, Any]:
    runner = RunnerSim()
    task_id, dedup_key = "task-b", "dedup-b"
    checks = _Assertions()

    runner.discover_and_claim(task_id, dedup_key)
    fault_at = _now()
    runner.network.go_down()
    dispatch_failed = _expect_network_failure(lambda: runner.dispatch(task_id))
    state_during_outage = runner.ledger.state(task_id)
    checks.check("dispatch_pre_submit_raises", dispatch_failed)
    checks.check("state_stays_claimed_not_submitted",
                 state_during_outage == CLAIMED_NOT_SUBMITTED,
                 state_during_outage)
    checks.check("not_submitted_during_outage",
                 runner.ledger.get(task_id)["submitted_count"] == 0)
    checks.check("not_done_during_outage", state_during_outage != DONE)
    checks.check("no_actual_dispatch_during_outage",
                 runner.dispatch_count == 0)

    runner.network.recover()
    recovered_at = _now()
    # Safe takeover/retry: same task, same dedup key.
    runner.discover_and_claim(task_id, dedup_key)
    runner.dispatch(task_id)
    record = runner.ledger.get(task_id)
    checks.check("retry_uses_same_dedup_key",
                 record["dedup_key"] == dedup_key, record["dedup_key"])
    checks.check("exactly_one_submitted_after_recovery",
                 record["submitted_count"] == 1, record["submitted_count"])
    checks.check("exactly_one_dispatch_after_recovery",
                 runner.dispatch_count == 1, runner.dispatch_count)
    checks.check("final_state_submitted",
                 runner.ledger.state(task_id) == SUBMITTED)

    return _record(
        "b_claimed_pre_submit_outage", fault_at, recovered_at, runner,
        task_id, checks,
        {
            "state_during_outage": state_during_outage,
            "dispatch_attempts": runner.dispatch_attempts,
            "submitted_count": record["submitted_count"],
            "dedup_key": dedup_key,
        },
    )


def scenario_c_submitted_response_lost() -> Dict[str, Any]:
    runner = RunnerSim()
    task_id, dedup_key = "task-c", "dedup-c"
    checks = _Assertions()

    runner.discover_and_claim(task_id, dedup_key)
    fault_at = _now()
    # Submission reaches the far side; the response is lost in the outage.
    runner.network.lose_response_after_submit = True
    dispatch_failed = _expect_network_failure(lambda: runner.dispatch(task_id))
    state_after_loss = runner.ledger.state(task_id)
    dispatch_before_recovery = runner.dispatch_count
    checks.check("dispatch_response_lost_raises", dispatch_failed)
    checks.check("state_is_submission_unknown",
                 state_after_loss == SUBMISSION_UNKNOWN, state_after_loss)
    checks.check("one_dispatch_before_recovery",
                 dispatch_before_recovery == 1, dispatch_before_recovery)

    runner.network.recover()
    recovered_at = _now()
    # Recovery pass: runner re-evaluates the task and must NOT resend.
    result = runner.dispatch(task_id)
    checks.check("recovery_dispatch_is_noop_unknown",
                 result == SUBMISSION_UNKNOWN, result)
    checks.check("dispatch_count_unchanged_after_recovery",
                 runner.dispatch_count == dispatch_before_recovery,
                 runner.dispatch_count)
    checks.check("server_submitted_exactly_once",
                 runner.server_submitted_count == 1,
                 runner.server_submitted_count)
    checks.check("final_state_submission_unknown",
                 runner.ledger.state(task_id) == SUBMISSION_UNKNOWN)

    return _record(
        "c_submitted_response_lost", fault_at, recovered_at, runner,
        task_id, checks,
        {
            "state_after_loss": state_after_loss,
            "dispatch_count_before_recovery": dispatch_before_recovery,
            "dispatch_count_after_recovery": runner.dispatch_count,
            "server_submitted_count": runner.server_submitted_count,
            "resend_blocked": runner.dispatch_count == dispatch_before_recovery,
            "dedup_key": dedup_key,
        },
    )


def scenario_d_readback_outage() -> Dict[str, Any]:
    runner = RunnerSim()
    task_id, dedup_key = "task-d", "dedup-d"
    checks = _Assertions()

    runner.discover_and_claim(task_id, dedup_key)
    runner.dispatch(task_id)
    runner.mark_replied(task_id)

    fault_at = _now()
    runner.network.go_down()
    readback_failed = _expect_network_failure(
        lambda: runner.readback_and_commit(task_id)
    )
    state_during_outage = runner.ledger.state(task_id)
    commit_during_outage = runner.ledger.get(task_id)["commit_count"]
    checks.check("readback_fetch_raises", readback_failed)
    checks.check("pointer_stays_replied", state_during_outage == REPLIED,
                 state_during_outage)
    checks.check("not_committed_during_outage", commit_during_outage == 0)

    runner.network.recover()
    recovered_at = _now()
    runner.readback_and_commit(task_id)
    runner.readback_and_commit(task_id)  # repeat pass must not re-commit
    record = runner.ledger.get(task_id)
    checks.check("exactly_one_commit_after_recovery",
                 record["commit_count"] == 1, record["commit_count"])
    checks.check("exactly_one_dispatch", runner.dispatch_count == 1)
    checks.check("final_state_done",
                 runner.ledger.state(task_id) == DONE)

    return _record(
        "d_readback_outage", fault_at, recovered_at, runner, task_id,
        checks,
        {
            "state_during_outage": state_during_outage,
            "commit_count_during_outage": commit_during_outage,
            "commit_count": record["commit_count"],
            "dedup_key": dedup_key,
        },
    )


SCENARIOS = (
    scenario_a_discovery_poll_outage,
    scenario_b_claimed_pre_submit_outage,
    scenario_c_submitted_response_lost,
    scenario_d_readback_outage,
)


def run_all_scenarios() -> List[Dict[str, Any]]:
    return [scenario() for scenario in SCENARIOS]


def main(argv: Optional[List[str]] = None) -> int:
    records = run_all_scenarios()
    summary = {
        "scenarios": records,
        "all_assertions_passed": all(
            record["assertions_all_passed"] for record in records
        ),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["all_assertions_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
