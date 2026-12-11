#!/usr/bin/env python3
"""Contract tests for pointer v1.0. Run: python3 -m pytest channel/test_validate_pointer.py
or plain: python3 channel/test_validate_pointer.py (stdlib unittest)."""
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


def claimed(**over):
    base = pending(status="claimed", run_id="run-20261211-001", attempt=1,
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
        s = claimed(status="submitted", updated_at="2026-12-11T07:42:00Z")
        r = claimed(status="replied", updated_at="2026-12-11T08:00:00Z",
                    result_ref="REVIEWS/ZERO-COST-CONTRACT-20261211-r1-run-20261211-001.md",
                    review_commit_sha="a" * 40)
        done = dict(r, status="committed", updated_at="2026-12-11T08:05:00Z")
        for old, new in [(p, c), (c, s), (s, r), (r, done)]:
            self.assert_legal(old, new)

    def test_committed_is_terminal_and_claim_is_not_completion(self):
        r = claimed(status="replied", result_ref="REVIEWS/x-r1.md",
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
                                               run_id="run-other-002"))

    def test_same_status_rewrite_is_idempotent_noop_only(self):
        self.assert_legal(claimed(), claimed(updated_at="2026-12-11T07:45:00Z"))
        self.assert_illegal(claimed(), claimed(attempt=2))

    def test_retryable_failure_recovers_with_new_run(self):
        failed, _ = load("valid-failed-retryable.json")
        back = pending(attempt=1, run_id="run-20261211-001",
                       last_error=failed["last_error"],
                       updated_at="2026-12-11T08:20:00Z")
        self.assert_legal(failed, back)
        again = dict(back, status="claimed", run_id="run-20261211-002",
                     attempt=2, updated_at="2026-12-11T08:21:00Z")
        self.assert_legal(back, again)

    def test_nonretryable_and_exhausted_failures_do_not_retry(self):
        failed, _ = load("valid-failed-retryable.json")
        hard = copy.deepcopy(failed)
        hard["last_error"] = {"code": "SUBMISSION_UNKNOWN",
                              "message": "UI submit outcome unknown",
                              "at": "2026-12-11T08:10:00Z", "retryable": False}
        self.assert_illegal(hard, pending(attempt=1, run_id="run-20261211-001",
                                          last_error=hard["last_error"]))
        exhausted = copy.deepcopy(failed)
        exhausted["attempt"] = vp.MAX_ATTEMPT
        self.assert_illegal(exhausted, pending(
            attempt=vp.MAX_ATTEMPT, run_id="run-20261211-001",
            last_error=exhausted["last_error"]))

    def test_claimed_back_to_pending_only_when_never_submitted(self):
        back = pending(attempt=1, run_id="run-20261211-001",
                       updated_at="2026-12-11T07:50:00Z")
        self.assert_legal(claimed(), back)
        unknown = dict(back, last_error={
            "code": "SUBMISSION_UNKNOWN", "message": "maybe submitted",
            "at": "2026-12-11T07:50:00Z", "retryable": False})
        self.assert_illegal(claimed(), unknown)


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
