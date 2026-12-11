"""Tests for milestone_guard.MilestoneGuard (stdlib unittest only)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import unittest

from milestone_guard import MilestoneGuard, MilestoneWriteFailed

PHASES = ("submitted", "replied", "finish")


class RecordingLedger:
    """Fake ledger callbacks; ``behaviour`` maps phase -> True/False/None/exc."""

    def __init__(self, behaviour=None):
        self.behaviour = behaviour or {}
        self.calls = []

    def _callback(self, phase):
        def run(task_id):
            self.calls.append((phase, task_id))
            action = self.behaviour.get(phase, True)
            if isinstance(action, BaseException):
                raise action
            return action

        return run

    def guard(self):
        return MilestoneGuard(
            mark_submitted=self._callback("submitted"),
            mark_replied=self._callback("replied"),
            finish=self._callback("finish"),
        )


def run_pipeline(guard, task_id="task-1"):
    """Mirror the runner: stages advance strictly in order."""
    guard.mark_submitted(task_id)
    guard.mark_replied(task_id)
    guard.finish(task_id)
    return "done-reported"


class MilestoneGuardTest(unittest.TestCase):
    def test_success_path_all_phases_pass(self):
        ledger = RecordingLedger()
        guard = ledger.guard()
        self.assertEqual(run_pipeline(guard), "done-reported")
        self.assertEqual(
            [phase for phase, _ in ledger.calls], list(PHASES)
        )
        self.assertEqual(guard.succeeded_phases, list(PHASES))
        self.assertIsNone(guard.failed_phase)

    def test_each_phase_returning_false_aborts_later_stages(self):
        for index, failing in enumerate(PHASES):
            with self.subTest(failing_phase=failing):
                ledger = RecordingLedger({failing: False})
                guard = ledger.guard()
                with self.assertRaises(MilestoneWriteFailed) as ctx:
                    run_pipeline(guard)
                exc = ctx.exception
                self.assertEqual(exc.phase, failing)
                self.assertEqual(exc.attempted_phase, failing)
                self.assertIs(exc.returned, False)
                self.assertIsNone(exc.cause)
                # Only phases up to and including the failure were invoked;
                # no later stage executed.
                self.assertEqual(
                    [phase for phase, _ in ledger.calls],
                    list(PHASES[: index + 1]),
                )
                self.assertEqual(
                    exc.succeeded_phases, list(PHASES[:index])
                )
                self.assertEqual(
                    guard.succeeded_phases, list(PHASES[:index])
                )
                self.assertEqual(guard.failed_phase, failing)

    def test_each_phase_raising_aborts_later_stages(self):
        for index, failing in enumerate(PHASES):
            with self.subTest(failing_phase=failing):
                boom = OSError("ledger disk full")
                ledger = RecordingLedger({failing: boom})
                guard = ledger.guard()
                with self.assertRaises(MilestoneWriteFailed) as ctx:
                    run_pipeline(guard)
                exc = ctx.exception
                self.assertEqual(exc.phase, failing)
                self.assertIs(exc.cause, boom)
                self.assertIs(exc.__cause__, boom)
                self.assertEqual(
                    [phase for phase, _ in ledger.calls],
                    list(PHASES[: index + 1]),
                )
                self.assertEqual(
                    exc.succeeded_phases, list(PHASES[:index])
                )

    def test_submitted_false_never_reports_success_stages(self):
        # The original runner_p2 bug: mark_submitted False, then replied /
        # done were still reported.  Guard must make that impossible.
        ledger = RecordingLedger({"submitted": False})
        guard = ledger.guard()
        with self.assertRaises(MilestoneWriteFailed):
            run_pipeline(guard)
        self.assertEqual(ledger.calls, [("submitted", "task-1")])
        self.assertEqual(guard.succeeded_phases, [])

    def test_failure_latches_even_if_caller_catches_and_continues(self):
        ledger = RecordingLedger({"submitted": False})
        guard = ledger.guard()
        with self.assertRaises(MilestoneWriteFailed):
            guard.mark_submitted("task-1")
        # Caller swallows the error and tries later stages anyway: the
        # callbacks must not run.
        for attempt in (guard.mark_replied, guard.finish, guard.mark_submitted):
            with self.assertRaises(MilestoneWriteFailed) as ctx:
                attempt("task-1")
            self.assertEqual(ctx.exception.phase, "submitted")
        self.assertEqual(ledger.calls, [("submitted", "task-1")])

    def test_none_return_is_failure_fail_closed(self):
        ledger = RecordingLedger({"replied": None})
        guard = ledger.guard()
        with self.assertRaises(MilestoneWriteFailed) as ctx:
            run_pipeline(guard)
        self.assertEqual(ctx.exception.phase, "replied")
        self.assertIsNone(ctx.exception.returned)
        self.assertEqual(
            [phase for phase, _ in ledger.calls], ["submitted", "replied"]
        )

    def test_repeat_of_succeeded_phase_does_not_reinvoke_callback(self):
        ledger = RecordingLedger()
        guard = ledger.guard()
        self.assertTrue(guard.mark_submitted("task-1"))
        self.assertTrue(guard.mark_submitted("task-1"))
        self.assertEqual(ledger.calls, [("submitted", "task-1")])
        self.assertEqual(guard.succeeded_phases, ["submitted"])

    def test_arguments_pass_through(self):
        seen = []

        def finish(task_id, note=None):
            seen.append((task_id, note))
            return True

        guard = MilestoneGuard(
            mark_submitted=lambda task_id: True,
            mark_replied=lambda task_id: True,
            finish=finish,
        )
        guard.mark_submitted("t")
        guard.mark_replied("t")
        guard.finish("t", note="ok")
        self.assertEqual(seen, [("t", "ok")])


if __name__ == "__main__":
    unittest.main()
