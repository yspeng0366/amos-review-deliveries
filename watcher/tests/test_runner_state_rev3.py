#!/usr/bin/env python3
"""Rev3 B-4/B-5 bypass regressions (zero-cost Rev2 review §3).

B-4: success finish() only from phase=replied; claimed_not_submitted /
submission_started / submitted must return False with state unchanged.
B-5: retryable=True must not widen a non-retryable error classification.
RED on Rev2 runner_state.py.
"""
import sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner_state import TaskLedger

SHA = "a" * 40
T0 = 1000.0


class Rev3Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.led = TaskLedger(Path(self.dir.name) / "ledger.sqlite")

    def tearDown(self):
        self.dir.cleanup()

    def claim(self, run="run-1", now=T0, lease=1000):
        return self.led.claim("t1", SHA, 1, run, lease_seconds=lease, now=now)


class B4FinishSuccessOnlyFromReplied(Rev3Base):
    def assert_finish_rejected(self, phase):
        st = self.led.status("t1", SHA, 1)
        self.assertEqual((st["state"], st["phase"]), ("claimed", phase))

    def test_finish_from_claimed_not_submitted_rejected(self):
        f = self.claim()
        self.assertFalse(self.led.finish("t1", SHA, 1, f,
                                         result_ref="REVIEWS/x.md", now=T0 + 1))
        self.assert_finish_rejected("claimed_not_submitted")

    def test_finish_from_submission_started_rejected(self):
        f = self.claim()
        self.led.mark_submission_started("t1", SHA, 1, f, now=T0 + 1)
        self.assertFalse(self.led.finish("t1", SHA, 1, f,
                                         result_ref="REVIEWS/x.md", now=T0 + 2))
        self.assert_finish_rejected("submission_started")

    def test_finish_from_submitted_rejected(self):
        f = self.claim()
        self.led.mark_submission_started("t1", SHA, 1, f, now=T0 + 1)
        self.led.mark_submitted("t1", SHA, 1, f, now=T0 + 2)
        self.assertFalse(self.led.finish("t1", SHA, 1, f,
                                         result_ref="REVIEWS/x.md", now=T0 + 3))
        self.assert_finish_rejected("submitted")

    def test_finish_from_replied_succeeds(self):
        f = self.claim()
        self.led.mark_submission_started("t1", SHA, 1, f, now=T0 + 1)
        self.led.mark_submitted("t1", SHA, 1, f, now=T0 + 2)
        self.led.mark_replied("t1", SHA, 1, f, now=T0 + 3)
        self.assertTrue(self.led.finish("t1", SHA, 1, f,
                                        result_ref="REVIEWS/x.md", now=T0 + 4))
        st = self.led.status("t1", SHA, 1)
        self.assertEqual((st["state"], st["phase"]), ("done", "done"))


class B5RetryableTrueCannotWiden(Rev3Base):
    def check_not_retryable(self, code):
        f = self.claim()
        self.assertTrue(self.led.finish(
            "t1", SHA, 1, f, error=code.lower(), error_code=code,
            retryable=True, now=T0 + 1))
        st = self.led.status("t1", SHA, 1)
        self.assertFalse(st["retryable"], code)
        self.assertIsNone(st["next_retry_at"], code)
        self.assertIsNone(self.claim(run="run-2", now=T0 + 10**7), code)

    def test_sha_mismatch_retryable_true_still_not_retryable(self):
        self.check_not_retryable("SHA_MISMATCH")

    def test_result_mismatch_retryable_true_still_not_retryable(self):
        self.check_not_retryable("RESULT_MISMATCH")

    def test_unknown_code_retryable_true_fail_closed(self):
        self.check_not_retryable("NOPE_UNKNOWN")

    def test_retryable_false_still_tightens(self):
        f = self.claim()
        self.led.finish("t1", SHA, 1, f, error="ui timeout",
                        error_code="UI_TIMEOUT", retryable=False, now=T0 + 1)
        self.assertFalse(self.led.status("t1", SHA, 1)["retryable"])


if __name__ == "__main__":
    unittest.main()
