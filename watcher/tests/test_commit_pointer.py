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
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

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


def with_submission(**submission_overrides):
    """Legal replied pointer with selected submission fields broken."""
    pointer = make_pointer()
    submission = json.loads(json.dumps(pointer["submission"]))
    evidence = submission_overrides.pop("evidence", None)
    submission.update(submission_overrides)
    if evidence is not None:
        submission["evidence"].update(evidence)
    pointer["submission"] = submission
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
        """Push a replacement pointer to origin; return the new head."""
        seed = Path(self.tmp.name) / "reseed"
        if not seed.exists():
            subprocess.run(["git", "clone", str(self.origin), str(seed)],
                           check=True, capture_output=True)
            self.configure(seed)
        git(seed, "fetch", "origin", "master")
        git(seed, "checkout", "-B", "master", "origin/master")
        (seed / REL).write_text(json.dumps(pointer, indent=2) + "\n")
        git(seed, "add", REL)
        git(seed, "commit", "-m", "reseed pointer")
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

    def test_proof_less_replied_rejected_repo_untouched(self):
        # F3: commit_pointer independently full-validates the old
        # pointer; every broken-submission variant is refused and the
        # origin pointer stays replied at the seeded head.
        missing_key = make_pointer()
        del missing_key["submission"]
        cases = [
            ("submission key missing", missing_key),
            ("submission null", make_pointer(submission=None)),
            ("phase not submitted",
             with_submission(phase="started",
                             evidence={"kind": "submit_started"})),
            ("attempt_id bound to another run",
             with_submission(attempt_id="run99")),
            ("evidence kind not ui_confirmed",
             with_submission(evidence={"kind": "claim_checkpoint"})),
            ("evidence at not UTC",
             with_submission(evidence={"at": "2026-12-01 00:01:00"})),
            ("evidence detail empty",
             with_submission(evidence={"detail": ""})),
        ]
        for name, pointer in cases:
            with self.subTest(case=name):
                head = self.replace_origin_pointer(pointer)
                rc, out, err = self.run_cli()
                self.assertNotEqual(rc, 0)
                self.assertEqual(out, "")
                self.assertIn("rejected by authoritative validator", err)
                self.assertEqual(self.origin_head(), head)
                self.assertEqual(self.origin_pointer()["status"], "replied")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_proof_less_already_committed_not_affirmed(self):
        head = self.replace_origin_pointer(
            make_pointer(status="committed", submission=None))
        rc, out, err = self.run_cli()
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertEqual(self.origin_head(), head)

    def test_validator_unavailable_fails_closed_repo_untouched(self):
        # Validator cannot be loaded -> non-zero exit, never a skipped
        # validation, repository untouched.
        head = self.origin_head()
        missing = [Path(self.tmp.name) / "no-such-validate_pointer.py"]
        with mock.patch.object(commit_pointer,
                               "_validate_pointer_candidates",
                               return_value=missing):
            rc, out, err = self.run_cli()
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn("validator unavailable", err)
        self.assertEqual(self.origin_head(), head)
        self.assertEqual(self.origin_pointer()["status"], "replied")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_broken_validator_file_fails_closed(self):
        broken = Path(self.tmp.name) / "validate_pointer.py"
        broken.write_text("raise RuntimeError('boom')\n")
        head = self.origin_head()
        with mock.patch.object(commit_pointer,
                               "_validate_pointer_candidates",
                               return_value=[broken]):
            rc, out, err = self.run_cli()
        self.assertNotEqual(rc, 0)
        self.assertIn("validator unavailable", err)
        self.assertEqual(self.origin_head(), head)
        self.assertEqual(self.origin_pointer()["status"], "replied")


if __name__ == "__main__":
    unittest.main(verbosity=2)
