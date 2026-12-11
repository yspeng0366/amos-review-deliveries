#!/usr/bin/env python3
"""Rev3 A-2: submitted history must never reopen via failed -> pending.

RED on Rev2 validator: failed->pending only excluded started/unknown/missing
proof, so claimed->submitted->failed(retryable=true)->pending passed and
decide_action returned EXECUTE for a task already delivered to the UI.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import validate_pointer as vp  # noqa: E402
from test_validate_pointer import claimed, pending, submission  # noqa: E402

ERR = {"code": "GITHUB_WRITE_FAILED", "message": "writeback failed",
       "retryable": True, "at": "2026-12-11T08:05:00Z"}


def submitted_failed(**over):
    base = claimed(status="failed", submission=submission("submitted"),
                   last_error=dict(ERR),
                   updated_at="2026-12-11T08:05:00Z")
    base.update(over)
    return base


class A2SubmittedHistoryNeverReopens(unittest.TestCase):
    def test_submitted_failed_to_pending_rejected(self):
        old = submitted_failed()
        new = submitted_failed(status="pending", last_error=dict(ERR),
                               updated_at="2026-12-11T08:06:00Z")
        self.assertNotEqual(vp.validate_transition(old, new), [])

    def test_pending_with_submitted_phase_invalid(self):
        p = submitted_failed(status="pending")
        self.assertNotEqual(vp.validate_pointer(p), [])

    def test_decide_action_never_execute_submitted_history(self):
        p = submitted_failed(status="pending")
        self.assertNotEqual(vp.decide_action(p, set()), "EXECUTE")

    def test_not_started_failed_to_pending_still_legal(self):
        # Provably never submitted + retryable: the one legal retry edge.
        old = claimed(status="failed", last_error=dict(ERR),
                      updated_at="2026-12-11T08:05:00Z")
        new = claimed(status="pending", last_error=dict(ERR),
                      updated_at="2026-12-11T08:06:00Z")
        self.assertEqual(vp.validate_pointer(new), [])
        self.assertEqual(vp.validate_transition(old, new), [])


if __name__ == "__main__":
    unittest.main()
