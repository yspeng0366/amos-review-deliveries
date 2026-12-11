#!/usr/bin/env python3
"""Tests for watcher/commit_pointer.py against a temporary bare origin
plus clones (no network, no deliveries repo).  Run: python3 -m unittest
discover -s watcher/tests -p test_commit_pointer.py -v  (from repo root)"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import commit_pointer
from commit_pointer import main

DELIVERY_SHA = "a" * 40
REVIEW_SHA = "b" * 40
TASK_ID = "T-1"
REL = f"chatgpt-inbox/{TASK_ID}.json"


def make_pointer(**overrides):
    pointer = {
        "schema_version": "1.1",
        "task_id": TASK_ID,
        "delivery_sha": DELIVERY_SHA,
        "review_round": 2,
        "artifact_refs": ["REVIEWS/T-1-r2-run42.md"],
        "requested_at": "2026-12-01T00:00:00Z",
        "status": "replied",
        "run_id": "run42",
        "result_ref": "REVIEWS/T-1-r2-run42.md",
        "review_commit_sha": REVIEW_SHA,
        "attempt": 1,
        "submission": {
            "phase": "submitted",
            "attempt_id": "run42",
            "evidence": {"kind": "ui_confirmed",
                         "at": "2026-12-01T00:01:00Z",
                         "detail": "UI accepted the message"},
        },
        "last_error": None,
        "updated_at": "2026-12-01T00:02:00Z",
    }
    pointer.update(overrides)
    return pointer


def git(cwd, *args):
    proc = subprocess.run(["git", "-C", str(cwd), *args],
                          capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {proc.stderr}")
    return proc.stdout.strip()


class CommitPointerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.origin = root / "origin.git"
        subprocess.run(["git", "init", "--bare", "-b", "master",
                        str(self.origin)], check=True, capture_output=True)
        seed = root / "seed"
        subprocess.run(["git", "clone", str(self.origin), str(seed)],
                       check=True, capture_output=True)
        self.configure(seed)
        (seed / "chatgpt-inbox").mkdir()
        (seed / REL).write_text(json.dumps(make_pointer(), indent=2) + "\n")
        git(seed, "add", REL)
        git(seed, "commit", "-m", "seed replied pointer")
        git(seed, "push", "origin", "master")
        self.repo = root / "work"
        subprocess.run(["git", "clone", str(self.origin), str(self.repo)],
                       check=True, capture_output=True)
        self.configure(self.repo)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def configure(repo):
        git(repo, "config", "user.name", "test")
        git(repo, "config", "user.email", "test@localhost")

    def run_cli(self, **overrides):
        args = {
            "--repo-dir": str(self.repo),
            "--task-id": TASK_ID,
            "--delivery-sha": DELIVERY_SHA,
            "--review-round": "2",
            "--run-id": "run42",
            "--result-ref": "REVIEWS/T-1-r2-run42.md",
            "--review-commit-sha": REVIEW_SHA,
        }
        args.update(overrides)
        argv = [item for pair in args.items() for item in pair]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(argv)
        return rc, out.getvalue().strip(), err.getvalue().strip()

    def origin_head(self):
        return git(self.origin, "rev-parse", "master")

    def origin_pointer(self):
        return json.loads(git(self.origin, "show", f"master:{REL}"))

    def replace_origin_pointer(self, pointer):
        """Push a mutated pointer to origin (identity fields unchanged
        unless the caller changed them); return the new origin head."""
        root = Path(self.tmp.name)
        seed = root / f"seed-{len(list(root.glob('seed-*')))}"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(seed)],
                       check=True, capture_output=True)
        self.configure(seed)
        (seed / REL).write_text(json.dumps(pointer, indent=2) + "\n")
        git(seed, "add", REL)
        git(seed, "commit", "-m", "mutate pointer")
        git(seed, "push", "origin", "master")
        return self.origin_head()


class TestCommitPointer(CommitPointerTestCase):
    def test_committed_success(self):
        before = self.origin_head()
        rc, out, _ = self.run_cli()
        self.assertEqual((rc, out), (0, "committed"))
        self.assertNotEqual(self.origin_head(), before)
        pointer = self.origin_pointer()
        self.assertEqual(pointer["status"], "committed")
        self.assertNotEqual(pointer["updated_at"], "2026-12-01T00:02:00Z")
        self.assertTrue(pointer["updated_at"].endswith("Z"))
        expected = make_pointer(status="committed",
                                updated_at=pointer["updated_at"])
        self.assertEqual(pointer, expected)  # every other field unchanged
        self.assertEqual(
            git(self.origin, "log", "-1", "--format=%s", "master"),
            "committed(T-1): r2 run run42")
        changed = git(self.origin, "diff-tree", "--no-commit-id",
                      "--name-only", "-r", "master")
        self.assertEqual(changed, REL)  # only the pointer file

    def test_already_idempotent_no_new_commit(self):
        rc, out, _ = self.run_cli()
        self.assertEqual((rc, out), (0, "committed"))
        head = self.origin_head()
        rc, out, _ = self.run_cli()
        self.assertEqual((rc, out), (0, "already"))
        self.assertEqual(self.origin_head(), head)

    def test_identity_mismatch_rejected_repo_untouched(self):
        head = self.origin_head()
        for overrides in ({"--delivery-sha": "c" * 40},
                          {"--run-id": "run99"},
                          {"--review-round": "3"},
                          {"--result-ref": "REVIEWS/other.md"},
                          {"--review-commit-sha": "d" * 40}):
            with self.subTest(overrides=overrides):
                rc, out, err = self.run_cli(**overrides)
                self.assertNotEqual(rc, 0)
                self.assertEqual(out, "")
                self.assertIn("identity mismatch", err)
                self.assertEqual(self.origin_head(), head)
                self.assertEqual(self.origin_pointer()["status"], "replied")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_dirty_working_tree_refused_not_forced(self):
        head = self.origin_head()
        (self.repo / "scratch.txt").write_text("uncommitted\n")
        rc, out, err = self.run_cli()
        self.assertNotEqual(rc, 0)
        self.assertIn("not clean", err)
        self.assertEqual(self.origin_head(), head)
        self.assertEqual((self.repo / "scratch.txt").read_text(),
                         "uncommitted\n")



class TestSubmissionProofGate(CommitPointerTestCase):
    """F3 (zero-cost E2E Rev2): the committer independently validates
    the complete old pointer (authoritative v1.1 validator + explicit
    submitted/ui_confirmed binding) and the proposed transition before
    pushing.  Proof-less/malformed pointers are refused with origin
    untouched; a missing/broken validator fails closed, never skips."""

    def mutations(self):
        def sub(**kw):
            record = {"phase": "submitted", "attempt_id": "run42",
                      "evidence": {"kind": "ui_confirmed",
                                   "at": "2026-12-01T00:01:00Z",
                                   "detail": "UI accepted the message"}}
            record.update(kw)
            return record

        def ev(**kw):
            evidence = {"kind": "ui_confirmed",
                        "at": "2026-12-01T00:01:00Z",
                        "detail": "UI accepted the message"}
            evidence.update(kw)
            return sub(evidence=evidence)

        missing = make_pointer()
        del missing["submission"]
        return {
            "submission_missing": missing,
            "submission_null": make_pointer(submission=None),
            "submission_not_object": make_pointer(submission="submitted"),
            "evidence_missing": make_pointer(
                submission={"phase": "submitted", "attempt_id": "run42"}),
            "phase_started": make_pointer(submission=sub(
                phase="started",
                evidence={"kind": "submit_started",
                          "at": "2026-12-01T00:01:00Z",
                          "detail": "about to send"})),
            "attempt_id_wrong_run": make_pointer(
                submission=sub(attempt_id="run99")),
            "evidence_kind_wrong": make_pointer(
                submission=ev(kind="claim_checkpoint")),
            "evidence_at_offset_not_utc_z": make_pointer(
                submission=ev(at="2026-12-01T00:01:00+00:00")),
            "evidence_at_garbage": make_pointer(
                submission=ev(at="yesterday-ish")),
            "evidence_at_impossible_date": make_pointer(
                submission=ev(at="2026-13-01T00:01:00Z")),
            "evidence_detail_empty": make_pointer(
                submission=ev(detail="")),
            "evidence_detail_blank": make_pointer(
                submission=ev(detail="   ")),
            "evidence_detail_too_long": make_pointer(
                submission=ev(detail="x" * 2001)),
            "attempt_zero": make_pointer(attempt=0),
            "attempt_over_budget": make_pointer(attempt=6),
            "schema_version_old": make_pointer(schema_version="1.0"),
            "unknown_field": make_pointer(surprise="field"),
        }

    def test_invalid_old_pointer_refused_origin_untouched(self):
        for name, pointer in self.mutations().items():
            with self.subTest(case=name):
                head = self.replace_origin_pointer(pointer)
                rc, out, err = self.run_cli()
                self.assertNotEqual(rc, 0)
                self.assertEqual(out, "")
                self.assertIn("pointer", err)
                self.assertEqual(self.origin_head(), head)
                self.assertEqual(self.origin_pointer()["status"], "replied")

    def test_proofless_already_committed_not_acknowledged(self):
        # "already" is also a commit acknowledgement: a committed
        # pointer without submission proof must not be rubber-stamped.
        head = self.replace_origin_pointer(
            make_pointer(status="committed", submission=None))
        rc, out, err = self.run_cli()
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertEqual(self.origin_head(), head)

    def test_validator_load_failure_fails_closed(self):
        head = self.origin_head()
        with mock.patch.object(
                commit_pointer, "_load_authoritative_validator",
                side_effect=RuntimeError("validator gone"), create=True):
            rc, out, err = self.run_cli()
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn("validator", err)
        self.assertEqual(self.origin_head(), head)
        self.assertEqual(self.origin_pointer()["status"], "replied")
        # Recovery: with the validator back, the valid pointer commits.
        rc, out, _ = self.run_cli()
        self.assertEqual((rc, out), (0, "committed"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
