#!/usr/bin/env python3
"""Integration tests for runner_p2 MilestoneGuard wiring (tmp dirs only,
fake send_and_wait, no browser/network). Run from repo root:
python3 -m unittest discover -s watcher/tests -p test_runner_p2_guard.py -v
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runner_p2
from runner_state import TaskLedger

SHA = "a" * 40


class FailingLedger(TaskLedger):
    """Real ledger with one milestone forced to return False."""
    fail_phase = None

    def mark_submitted(self, *a, **kw):
        if self.fail_phase == "submitted":
            return False
        return super().mark_submitted(*a, **kw)

    def mark_replied(self, *a, **kw):
        if self.fail_phase == "replied":
            return False
        return super().mark_replied(*a, **kw)

    def finish(self, *a, **kw):
        if self.fail_phase == "finish" and not kw.get("error"):
            return False
        return super().finish(*a, **kw)


class RunnerP2GuardTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db = str(root / "runner.db")
        self.lock = str(root / "runner.lock")
        self.heartbeat = str(root / "heartbeat.json")
        self._orig_ledger = runner_p2.TaskLedger
        self._orig_send = runner_p2.send_and_wait

    def tearDown(self):
        runner_p2.TaskLedger = self._orig_ledger
        runner_p2.send_and_wait = self._orig_send
        self._tmp.cleanup()

    def run_runner(self, fail_phase=None, send=None):
        FailingLedger.fail_phase = fail_phase
        runner_p2.TaskLedger = FailingLedger
        if send is None:
            def send(url, text, on_submitted=None):
                # Mirror send_pointer: callback invoked unguarded after
                # submission confirmation; exceptions propagate.
                if on_submitted is not None:
                    on_submitted()
                return "reply text"
        runner_p2.send_and_wait = send
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = runner_p2.main([
                "--task-id", "task-1", "--delivery-sha", SHA,
                "--review-round", "1", "--run-id", "run-1",
                "--url", "https://chatgpt.com/c/example",
                "--text", "pointer", "--result-ref", "REVIEWS/x.md",
                "--db", self.db, "--lock", self.lock,
                "--heartbeat", self.heartbeat])
        return code, json.loads(buf.getvalue().strip().splitlines()[-1])

    def heartbeat_state(self):
        return json.loads(Path(self.heartbeat).read_text())["state"]

    def test_success_path_done(self):
        code, out = self.run_runner()
        self.assertEqual(code, 0)
        self.assertEqual(out["result"], "done")
        self.assertEqual(self.heartbeat_state(), "idle")

    def test_each_milestone_failure_aborts_without_done(self):
        expected_succeeded = {
            "submitted": [],
            "replied": ["submitted"],
            "finish": ["submitted", "replied"],
        }
        for phase, succeeded in expected_succeeded.items():
            with self.subTest(phase=phase):
                # Fresh ledger per phase.
                Path(self.db).unlink(missing_ok=True)
                code, out = self.run_runner(fail_phase=phase)
                self.assertEqual(code, 1)
                self.assertEqual(out["result"], "milestone_write_failed")
                self.assertEqual(out["phase"], phase)
                self.assertEqual(out["succeeded"], succeeded)
                self.assertNotIn("done",
                                 [p["phase"] for p in out["phases"]])
                self.assertEqual(self.heartbeat_state(), "degraded")

    def test_submission_unconfirmed_still_classified_separately(self):
        def send(url, text, on_submitted=None):
            raise runner_p2.SubmissionUnconfirmed("composer never cleared")
        code, out = self.run_runner(send=send)
        self.assertEqual(code, 1)
        self.assertEqual(out["result"], "submission_unknown")
        self.assertEqual(self.heartbeat_state(), "degraded")


if __name__ == "__main__":
    unittest.main()
