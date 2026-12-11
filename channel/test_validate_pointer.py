#!/usr/bin/env python3
"""Contract tests for pointer v1.1. Run: python3 -m pytest channel/test_validate_pointer.py
or plain: python3 channel/test_validate_pointer.py (stdlib unittest).

Rev2 A-1: claimed -> pending requires explicit auditable not_submitted proof
(submission.phase == "not_started" with claim_checkpoint evidence bound to the
run). last_error=null alone no longer passes; phase started/unknown or a
missing proof must go failed/SUBMISSION_UNKNOWN and never auto-resend.
The A-1 fault tests below are RED against the pre-Rev2 validator (which had
no submission field and let any claimed pointer return to pending on
last_error=null); see evidence/zero_cost_rev2_a_tests.txt."""
import copy
import glob
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import validate_pointer as vp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name):
    with open(os.path.join(HERE, "examples", name), "rb") as fh:
        raw = fh.read()
    return json.loads(raw), raw


def pending(**over):
    obj, _ = load("valid-pending.json")
    obj.update(over)
    return obj


def submission(phase="not_started", attempt_id="run-20261211-001", **ev):
    kinds = {"not_started": "claim_checkpoint", "started": "submit_started",
             "submitted": "ui_confirmed", "unknown": "outcome_unknown"}
    evidence = {"kind": kinds[phase], "at": "2026-12-11T07:41:00Z",
                "detail": f"auditable {phase} evidence for {attempt_id}"}
    evidence.update(ev)
    return {"phase": phase, "attempt_id": attempt_id, "evidence": evidence}


def claimed(**over):
    base = pending(status="claimed", run_id="run-20261211-001", attempt=1,
                   submission=submission(),
                   updated_at="2026-12-11T07:41:00Z")
    base.update(over)
    return base


class TestExamples(unittest.TestCase):
    def test_valid_examples_pass(self):
        for path in sorted(glob.glob(os.path.join(HERE, "examples", "valid-*.json"))):
            with open(path, "rb") as fh:
                raw = fh.read()
            self.assertEqual(vp.validate_pointer(json.loads(raw), raw), [], path)

    def test_invalid_examples_rejected(self):
        paths = sorted(glob.glob(os.path.join(HERE, "examples", "invalid-*.json")))
        self.assertGreaterEqual(len(paths), 8)
        for path in paths:
            with open(path, "rb") as fh:
                raw = fh.read()
            self.assertNotEqual(vp.validate_pointer(json.loads(raw), raw), [], path)

    def test_schema_agrees_where_expressible(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema not installed; validator is authoritative")
        with open(os.path.join(HERE, "pointer.schema.json")) as fh:
            schema = json.load(fh)
        jsonschema.Draft202012Validator.check_schema(schema)
        validator = jsonschema.Draft202012Validator(schema)
        for path in sorted(glob.glob(os.path.join(HERE, "examples", "valid-*.json"))):
            with open(path) as fh:
                self.assertEqual(list(validator.iter_errors(json.load(fh))), [], path)
        # Path-allowlist and pinned-URL rules exceed JSON Schema and are
        # validator-only by design; every other invalid example must also
        # fail the schema.
        schema_only_ok = {"invalid-path-traversal.json", "invalid-unpinned-url.json"}
        for path in sorted(glob.glob(os.path.join(HERE, "examples", "invalid-*.json"))):
            if os.path.basename(path) in schema_only_ok:
                continue
            with open(path) as fh:
                self.assertNotEqual(list(validator.iter_errors(json.load(fh))), [], path)


class TestReplayDedup(unittest.TestCase):
    def test_same_pointer_replay_never_reexecutes(self):
        seen = set()
        executions = 0
        for _ in range(3):  # watcher polls the identical pointer thrice
            pointer = pending()
            if vp.decide_action(pointer, seen) == "EXECUTE":
                executions += 1
                seen.add(vp.dedup_key(pointer))  # persisted at claim time
        self.assertEqual(executions, 1)

    def test_non_pending_and_seen_keys_skip(self):
        self.assertEqual(vp.decide_action(claimed(), set()), "SKIP_NOT_PENDING")
        key = vp.dedup_key(pending())
        self.assertEqual(vp.decide_action(pending(), {key}), "SKIP_REPLAY")
        # A new review_round is a new task version and may execute.
        self.assertEqual(vp.decide_action(pending(review_round=2), {key}), "EXECUTE")
        # A changed delivery_sha is likewise a new version.
        self.assertEqual(
            vp.decide_action(pending(delivery_sha="b" * 40), {key}), "EXECUTE")


class TestTransitions(unittest.TestCase):
    def assert_legal(self, old, new):
        self.assertEqual(vp.validate_pointer(new), [])
        self.assertEqual(vp.validate_transition(old, new), [])

    def assert_illegal(self, old, new):
        self.assertNotEqual(vp.validate_transition(old, new), [])

    def test_happy_path_to_committed(self):
        p, c = pending(), claimed()
        started = claimed(submission=submission("started"),
                          updated_at="2026-12-11T07:41:30Z")
        s = claimed(status="submitted", submission=submission("submitted"),
                    updated_at="2026-12-11T07:42:00Z")
        r = claimed(status="replied", submission=submission("submitted"),
                    updated_at="2026-12-11T08:00:00Z",
                    result_ref="REVIEWS/ZERO-COST-CONTRACT-20261211-r1-run-20261211-001.md",
                    review_commit_sha="a" * 40)
        done = dict(r, status="committed", updated_at="2026-12-11T08:05:00Z")
        for old, new in [(p, c), (c, started), (started, s), (s, r), (r, done)]:
            self.assert_legal(old, new)

    def test_committed_is_terminal_and_claim_is_not_completion(self):
        r = claimed(status="replied", submission=submission("submitted"),
                    result_ref="REVIEWS/x-r1.md",
                    review_commit_sha="a" * 40)
        done = dict(r, status="committed")
        self.assert_illegal(done, pending(attempt=1, run_id="run-20261211-001"))
        self.assert_illegal(claimed(), dict(r, status="committed"))  # skip replied
        self.assert_illegal(pending(), dict(r, status="committed"))  # skip all
        # committed may not silently swap the result it confirms
        self.assert_illegal(r, dict(r, status="committed",
                                    review_commit_sha="c" * 40))

    def test_identity_immutable(self):
        self.assert_illegal(pending(), claimed(delivery_sha="b" * 40))
        self.assert_illegal(pending(), claimed(review_round=2))
        self.assert_illegal(claimed(), claimed(status="submitted",
                                               submission=submission(
                                                   "submitted", "run-other-002"),
                                               run_id="run-other-002"))

    def test_same_status_rewrite_is_idempotent_noop_only(self):
        self.assert_legal(claimed(), claimed(updated_at="2026-12-11T07:45:00Z"))
        self.assert_illegal(claimed(), claimed(attempt=2))

    def test_retryable_failure_recovers_with_new_run(self):
        # Rev3 A-2: only a provably never-submitted (not_started) retryable
        # failure may reopen; submitted history is covered as illegal in
        # test_validate_pointer_rev3.py.
        failed, _ = load("valid-failed-retryable.json")
        failed["submission"] = submission("not_started")
        back = pending(attempt=1, run_id="run-20261211-001",
                       submission=failed["submission"],
                       last_error=failed["last_error"],
                       updated_at="2026-12-11T08:20:00Z")
        self.assert_legal(failed, back)
        again = dict(back, status="claimed", run_id="run-20261211-002",
                     submission=submission(attempt_id="run-20261211-002"),
                     attempt=2, updated_at="2026-12-11T08:21:00Z")
        self.assert_legal(back, again)

    def test_nonretryable_and_exhausted_failures_do_not_retry(self):
        failed, _ = load("valid-failed-retryable.json")
        hard = copy.deepcopy(failed)
        hard["submission"] = submission("unknown")
        hard["last_error"] = {"code": "SUBMISSION_UNKNOWN",
                              "message": "UI submit outcome unknown",
                              "at": "2026-12-11T08:10:00Z", "retryable": False}
        self.assert_illegal(hard, pending(attempt=1, run_id="run-20261211-001",
                                          submission=hard["submission"],
                                          last_error=hard["last_error"]))
        # Forging retryable=true does not reopen an unknown submission.
        forged = copy.deepcopy(hard)
        forged["last_error"]["retryable"] = True
        self.assert_illegal(forged, pending(attempt=1, run_id="run-20261211-001",
                                            submission=hard["submission"],
                                            last_error=forged["last_error"]))
        exhausted = copy.deepcopy(failed)
        exhausted["attempt"] = vp.MAX_ATTEMPT
        self.assert_illegal(exhausted, pending(
            attempt=vp.MAX_ATTEMPT, run_id="run-20261211-001",
            submission=exhausted["submission"],
            last_error=exhausted["last_error"]))

    def test_claimed_back_to_pending_only_when_never_submitted(self):
        # With explicit not_submitted proof carried unchanged: legal.
        back = pending(attempt=1, run_id="run-20261211-001",
                       submission=submission(),
                       updated_at="2026-12-11T07:50:00Z")
        self.assert_legal(claimed(), back)
        # last_error=null alone is NOT proof (the pre-Rev2 hole): a claimed
        # pointer with no submission record may not return to pending.
        no_proof = claimed(submission=None)
        self.assertNotEqual(vp.validate_pointer(no_proof), [])
        self.assert_illegal(no_proof, pending(
            attempt=1, run_id="run-20261211-001", submission=None,
            last_error=None, updated_at="2026-12-11T07:50:00Z"))
        # Dropping or rewriting the proof on the way back is also illegal.
        self.assert_illegal(claimed(), dict(back, submission=None))
        self.assert_illegal(claimed(), dict(
            back, submission=submission(detail="rewritten after the fact")))
        # Proof bound to a different attempt proves nothing about this run.
        self.assert_illegal(claimed(submission=submission(
            attempt_id="run-other-002")), back)
        unknown = dict(back, last_error={
            "code": "SUBMISSION_UNKNOWN", "message": "maybe submitted",
            "at": "2026-12-11T07:50:00Z", "retryable": False})
        self.assert_illegal(claimed(), unknown)

    def test_crash_before_send_click_with_proof_returns_to_pending(self):
        # Fault 1: runner claimed, persisted claim_checkpoint (not_started),
        # then crashed before touching the UI. Lease expiry may return the
        # pointer to pending; the proof rides along unchanged.
        crashed = claimed()
        back = pending(attempt=1, run_id="run-20261211-001",
                       submission=crashed["submission"],
                       updated_at="2026-12-11T07:56:00Z")
        self.assert_legal(crashed, back)
        # ...and a fresh claim may then execute with a new run/proof.
        again = dict(back, status="claimed", run_id="run-20261211-002",
                     submission=submission(attempt_id="run-20261211-002"),
                     attempt=2, updated_at="2026-12-11T07:57:00Z")
        self.assert_legal(back, again)

    def test_crash_after_send_click_before_state_persisted_no_return(self):
        # Fault 2: write-ahead marker phase=started was persisted, send was
        # clicked, runner crashed before recording the outcome. Returning to
        # pending (auto-resend) is forbidden; the only exit is
        # failed/SUBMISSION_UNKNOWN for manual UI check.
        started = claimed(submission=submission("started"),
                          updated_at="2026-12-11T07:41:30Z")
        self.assert_illegal(started, pending(
            attempt=1, run_id="run-20261211-001",
            submission=started["submission"], last_error=None,
            updated_at="2026-12-11T07:56:00Z"))
        # Claiming not_started after the fact does not help either.
        self.assert_illegal(started, pending(
            attempt=1, run_id="run-20261211-001", submission=submission(),
            updated_at="2026-12-11T07:56:00Z"))
        failed_unknown = claimed(
            status="failed", submission=submission("unknown"),
            last_error={"code": "SUBMISSION_UNKNOWN",
                        "message": "crashed after send click; outcome unknown",
                        "at": "2026-12-11T07:56:00Z", "retryable": False},
            updated_at="2026-12-11T07:56:00Z")
        self.assert_legal(started, failed_unknown)
        # A started claim may not fail as a plain retryable error either.
        self.assert_illegal(started, claimed(
            status="failed", submission=started["submission"],
            last_error={"code": "UI_TIMEOUT", "message": "no response",
                        "at": "2026-12-11T07:56:00Z", "retryable": True},
            updated_at="2026-12-11T07:56:00Z"))

    def test_response_lost_unknown_never_returns_to_pending(self):
        # Fault 3: send clicked, response/confirmation lost -> phase unknown.
        # Single-pointer: unknown is only valid as failed/SUBMISSION_UNKNOWN
        # with retryable=false; it is never a pending/claimed state.
        unknown_failed, _ = load("valid-failed-submission-unknown.json")
        self.assertEqual(vp.validate_pointer(unknown_failed), [])
        for status in ("pending", "claimed"):
            bad = dict(unknown_failed, status=status)
            self.assertNotEqual(vp.validate_pointer(bad), [], status)
        forged = copy.deepcopy(unknown_failed)
        forged["last_error"]["retryable"] = True
        self.assertNotEqual(vp.validate_pointer(forged), [])
        # Transition: unknown never goes back to pending (no auto-resend),
        # even with last_error cleared.
        self.assert_illegal(unknown_failed, pending(
            attempt=1, run_id="run-20261211-001",
            submission=unknown_failed["submission"], last_error=None,
            updated_at="2026-12-11T08:20:00Z"))

    def test_submission_phase_lifecycle_is_write_ahead_and_monotonic(self):
        # claimed -> submitted must pass through the persisted started
        # marker; jumping straight from not_started would reopen the
        # crash-after-click window with no evidence.
        self.assert_illegal(claimed(), claimed(
            status="submitted", submission=submission("submitted"),
            updated_at="2026-12-11T07:42:00Z"))
        started = claimed(submission=submission("started"),
                          updated_at="2026-12-11T07:41:30Z")
        self.assert_legal(claimed(), started)
        # Phase never moves backwards within an attempt.
        self.assert_illegal(started, claimed(
            updated_at="2026-12-11T07:42:00Z"))
        self.assert_legal(started, claimed(
            status="submitted", submission=submission("submitted"),
            updated_at="2026-12-11T07:42:00Z"))
        # Single-pointer phase/status consistency.
        self.assertNotEqual(vp.validate_pointer(claimed(
            submission=submission("submitted"))), [])
        self.assertNotEqual(vp.validate_pointer(pending(
            submission=submission())), [])  # attempt 0: no submission yet
        bad = claimed()
        bad["submission"] = dict(bad["submission"], surprise=True)
        self.assertNotEqual(vp.validate_pointer(bad), [])  # strict field set
        bad2 = claimed(submission=submission(kind="ui_confirmed"))
        self.assertNotEqual(vp.validate_pointer(bad2), [])  # kind/phase match

class TestGuards(unittest.TestCase):
    def test_credential_value_rejected_anywhere(self):
        bad = pending()
        bad["artifact_refs"] = ["REVIEWS/sk-" + "x" * 20 + ".md"]
        codes = {e["code"] for e in vp.validate_pointer(bad)}
        self.assertIn("SCHEMA_INVALID", codes)

    def test_pointer_size_cap(self):
        errors = vp.validate_pointer(pending(), raw_bytes=b"x" * (vp.MAX_POINTER_BYTES + 1))
        self.assertIn("POINTER_TOO_LARGE", {e["code"] for e in errors})

    def test_artifact_ref_allowlist(self):
        for ref in ["REVIEWS/a.md", "parallel/b.md", "lane-a/c.txt",
                    "evidence/MANIFEST_X.sha256",
                    "REPORT.md",
                    "https://github.com/yspeng0366/amos-review-deliveries/blob/"
                    + "a" * 40 + "/REVIEWS/a.md"]:
            self.assertIsNone(vp.check_artifact_ref(ref), ref)
        for ref in ["/etc/passwd.md", "src/secret.py", "REVIEWS/a.exe",
                    "https://github.com/o/r/blob/master/REVIEWS/a.md",
                    "REVIEWS//a.md", "chatgpt-inbox/../REVIEWS/a.md"]:
            self.assertIsNotNone(vp.check_artifact_ref(ref), ref)


if __name__ == "__main__":
    unittest.main(verbosity=2)
