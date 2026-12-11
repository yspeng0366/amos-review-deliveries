#!/usr/bin/env python3
"""Rev4 A-3: decide_action() must independently fail closed.

RED on Rev3 validator: decide_action only skipped pending pointers whose
submission.phase was present and != not_started, so an attempted pending
pointer (attempt >= 1) with missing/malformed/misbound not_started proof
still returned EXECUTE when called directly, despite its defense-in-depth
contract. Rev4: attempt == 0 executes only with submission null;
attempt >= 1 executes only with a complete _has_not_submitted_proof;
malformed attempt values fail closed too. Invalid cases return
SKIP_INVALID_OR_UNPROVEN (submitted/started/unknown history keeps
SKIP_SUBMITTED_HISTORY); none may return EXECUTE.
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import validate_pointer as vp  # noqa: E402
from test_validate_pointer import claimed, pending, submission  # noqa: E402


def attempted(**over):
    """Pending pointer after one claim, carrying complete not_started proof."""
    base = claimed(status="pending",
                   updated_at="2026-12-11T08:06:00Z")
    base.update(over)
    return base


class A3DecideActionFailClosed(unittest.TestCase):
    def assert_skip_invalid(self, pointer):
        self.assertEqual(vp.decide_action(pointer, set()),
                         "SKIP_INVALID_OR_UNPROVEN")

    # -- legal EXECUTE edges retained -------------------------------------
    def test_attempt0_initial_pending_executes(self):
        self.assertEqual(vp.decide_action(pending(), set()), "EXECUTE")

    def test_attempted_with_complete_proof_executes(self):
        p = attempted()
        self.assertEqual(vp.validate_pointer(p), [])
        self.assertEqual(vp.decide_action(p, set()), "EXECUTE")

    # -- attempt >= 1, proof missing / malformed --------------------------
    def test_attempted_submission_missing(self):
        self.assert_skip_invalid(attempted(submission=None))

    def test_attempted_submission_non_dict(self):
        for bad in ("not_started", ["not_started"], 1, True):
            with self.subTest(submission=bad):
                self.assert_skip_invalid(attempted(submission=bad))

    def test_attempted_submission_missing_fields(self):
        for field in ("phase", "attempt_id", "evidence"):
            sub = submission()
            del sub[field]
            with self.subTest(missing=field):
                self.assert_skip_invalid(attempted(submission=sub))

    def test_attempted_submission_extra_field(self):
        sub = submission()
        sub["extra"] = "x"
        self.assert_skip_invalid(attempted(submission=sub))

    def test_attempted_evidence_missing_fields(self):
        for field in ("kind", "at", "detail"):
            sub = submission()
            del sub["evidence"][field]
            with self.subTest(missing=field):
                self.assert_skip_invalid(attempted(submission=sub))

    def test_attempted_evidence_non_dict(self):
        sub = submission()
        sub["evidence"] = "claim_checkpoint"
        self.assert_skip_invalid(attempted(submission=sub))

    # -- attempt >= 1, proof present but unbound / wrong ------------------
    def test_attempted_attempt_id_mismatch(self):
        sub = submission(attempt_id="run-someone-else")
        self.assert_skip_invalid(attempted(submission=sub))

    def test_attempted_run_id_missing(self):
        self.assert_skip_invalid(attempted(run_id=None))

    def test_attempted_evidence_kind_wrong(self):
        sub = submission(kind="ui_confirmed")
        self.assert_skip_invalid(attempted(submission=sub))

    def test_attempted_evidence_timestamp_invalid(self):
        for bad_at in ("not-a-time", "", None, 12345):
            sub = submission(at=bad_at)
            with self.subTest(at=bad_at):
                self.assert_skip_invalid(attempted(submission=sub))

    def test_attempted_evidence_detail_invalid(self):
        for bad_detail in ("", "x" * 2001, None, 42):
            sub = submission(detail=bad_detail)
            with self.subTest(detail=repr(bad_detail)[:20]):
                self.assert_skip_invalid(attempted(submission=sub))

    # -- attempt == 0 must carry no submission ----------------------------
    def test_attempt0_with_submission_not_execute(self):
        p = pending(run_id="run-20261211-001", submission=submission())
        self.assert_skip_invalid(p)

    # -- malformed attempt values fail closed -----------------------------
    def test_malformed_attempt_values(self):
        for bad in ("1", 1.0, True, False, -1, None, [1],
                    vp.MAX_ATTEMPT + 1):
            p = attempted(attempt=bad)
            with self.subTest(attempt=repr(bad)):
                self.assert_skip_invalid(p)

    def test_attempt_missing(self):
        p = attempted()
        del p["attempt"]
        self.assert_skip_invalid(p)

    # -- submitted/started/unknown history keeps its distinct skip --------
    def test_submitted_history_still_distinct_skip(self):
        for phase in ("started", "submitted", "unknown"):
            p = attempted(submission=submission(phase))
            with self.subTest(phase=phase):
                self.assertEqual(vp.decide_action(p, set()),
                                 "SKIP_SUBMITTED_HISTORY")

    def test_no_invalid_case_ever_executes(self):
        # Belt and braces: mutate every proof component, never EXECUTE.
        base = attempted()
        mutations = []
        for path in (("submission",), ("submission", "phase"),
                     ("submission", "attempt_id"),
                     ("submission", "evidence"),
                     ("submission", "evidence", "kind"),
                     ("submission", "evidence", "at"),
                     ("submission", "evidence", "detail"),
                     ("run_id",), ("attempt",)):
            p = copy.deepcopy(base)
            node = p
            for key in path[:-1]:
                node = node[key]
            del node[path[-1]]
            mutations.append(p)
        for p in mutations:
            self.assertNotEqual(vp.decide_action(p, set()), "EXECUTE")


if __name__ == "__main__":
    unittest.main()
