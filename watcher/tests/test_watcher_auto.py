#!/usr/bin/env python3
"""Tests for watcher_auto (lane 1: resident watcher auto-discovery).

Pure standard library, fake pointer sources only -- no network, no delivery
repo access. Run:  python3 -m unittest test_watcher_auto -v
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import io
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path

import watcher_auto
from watcher_auto import (
    GitHubPointerSource,
    GitPointerSource,
    NetworkUnavailable,
    PointerSource,
    ResidentWatcher,
    authoritative_decide,
    build_pointer_text,
    default_decide,
    make_run_id,
    make_runner_dispatch,
)

SHA_A = "a" * 40
SHA_B = "b" * 40
HEAD = "c" * 40


def make_pointer(task_id="task-1", delivery_sha=SHA_A, review_round=1,
                 status="pending", attempt=0, requested_at="2026-12-11T10:00:00Z",
                 **extra):
    pointer = {
        "schema_version": "1.1",
        "task_id": task_id,
        "delivery_sha": delivery_sha,
        "review_round": review_round,
        "artifact_refs": ["REVIEWS/DELIVERY.md"],
        "requested_at": requested_at,
        "updated_at": requested_at,
        "status": status,
        "run_id": None,
        "result_ref": None,
        "review_commit_sha": None,
        "attempt": attempt,
        "submission": None,
        "last_error": None,
    }
    pointer.update(extra)
    return pointer


class FakeSource(PointerSource):
    """In-memory source; set .offline to simulate network failure."""

    def __init__(self, pointers=None, head=HEAD):
        self.pointers = list(pointers or [])  # [(path, dict)]
        self.head = head
        self.offline = False
        self.polls = 0

    def head_sha(self):
        self.polls += 1
        if self.offline:
            raise NetworkUnavailable("fake offline")
        return self.head

    def list_pointers(self):
        if self.offline:
            raise NetworkUnavailable("fake offline")
        # Deep-copy so watcher mutations cannot leak into the fixture.
        return [(path, json.loads(json.dumps(p))) for path, p in self.pointers]


class WatcherTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db = root / "state.db"
        self.status = root / "status.json"
        self.dispatched = []

    def tearDown(self):
        self._tmp.cleanup()

    def dispatch(self, pointer):
        self.dispatched.append(pointer)
        return {"status": "submitted", "run_id": pointer["run_id"]}

    def make_watcher(self, source, dispatch="default", **kwargs):
        if dispatch == "default":
            dispatch = self.dispatch
        return ResidentWatcher(source, self.db, self.status,
                               dispatch=dispatch, **kwargs)

    def ledger_rows(self):
        conn = sqlite3.connect(str(self.db))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM discovered ORDER BY task_id, review_round")]
        finally:
            conn.close()

    def read_status(self):
        return json.loads(self.status.read_text(encoding="utf-8"))


class TestAutoDiscovery(WatcherTestCase):
    def test_empty_then_pointer_appears_dispatches_once(self):
        source = FakeSource()
        with self.make_watcher(source) as watcher:
            summary = watcher.poll_once()
            self.assertEqual(summary["state"], "online")
            self.assertEqual(summary["dispatched"], [])
            self.assertEqual(self.dispatched, [])

            source.pointers = [("chatgpt-inbox/task-1.json", make_pointer())]
            summary = watcher.poll_once()
            self.assertEqual(len(summary["dispatched"]), 1)
            self.assertEqual(len(self.dispatched), 1)
            sent = self.dispatched[0]
            self.assertEqual(sent["task_id"], "task-1")
            self.assertEqual(sent["run_id"], "run-task-1-r1-1")

            status = self.read_status()
            self.assertEqual(status["state"], "online")
            self.assertEqual(status["last_head"], HEAD)
            self.assertEqual(status["discovered_total"], 1)
            self.assertEqual(status["last_dispatch"]["task_id"], "task-1")
            self.assertTrue(status["last_poll_at"])

    def test_repeat_poll_does_not_resend(self):
        source = FakeSource([("chatgpt-inbox/task-1.json", make_pointer())])
        with self.make_watcher(source) as watcher:
            for _ in range(3):
                watcher.poll_once()
        self.assertEqual(len(self.dispatched), 1)
        rows = self.ledger_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["action"], "dispatched")
        self.assertIn("submitted", rows[0]["outcome"])

    def test_restart_same_db_does_not_resend(self):
        source = FakeSource([("chatgpt-inbox/task-1.json", make_pointer())])
        with self.make_watcher(source) as watcher:
            watcher.poll_once()
        self.assertEqual(len(self.dispatched), 1)
        # New watcher instance (process restart) over the same state DB.
        with self.make_watcher(source) as watcher2:
            summary = watcher2.poll_once()
            self.assertEqual(summary["dispatched"], [])
            self.assertEqual(summary["skipped"][0]["reason"],
                             "already_discovered")
        self.assertEqual(len(self.dispatched), 1)

    def test_network_failure_then_recovery_dispatches_once(self):
        source = FakeSource([("chatgpt-inbox/task-1.json", make_pointer())])
        source.offline = True
        with self.make_watcher(source) as watcher:
            summary = watcher.poll_once()
            self.assertEqual(summary["state"], "offline")
            self.assertEqual(self.dispatched, [])
            status = self.read_status()
            self.assertEqual(status["state"], "offline")
            self.assertEqual(status["discovered_total"], 0)  # ledger untouched
            self.assertEqual(self.ledger_rows(), [])

            source.offline = False
            watcher.poll_once()
            self.assertEqual(len(self.dispatched), 1)

            # A later outage + recovery still must not resend.
            source.offline = True
            watcher.poll_once()
            source.offline = False
            watcher.poll_once()
            self.assertEqual(len(self.dispatched), 1)
            self.assertEqual(self.read_status()["state"], "online")

    def test_non_pending_skipped_and_ledgered(self):
        proof = {"phase": "not_started", "attempt_id": "run-task-1-r1-1",
                 "evidence": {"kind": "claim_checkpoint",
                              "at": "2026-12-11T10:05:00Z",
                              "detail": "claim checkpoint"}}
        submitted = {"phase": "submitted", "attempt_id": "run-task-2-r1-1",
                     "evidence": {"kind": "ui_confirmed",
                                  "at": "2026-12-11T10:06:00Z",
                                  "detail": "ui confirmed"}}
        source = FakeSource([
            ("chatgpt-inbox/task-1.json",
             make_pointer(status="claimed", attempt=1,
                          run_id="run-task-1-r1-1", submission=proof)),
            ("chatgpt-inbox/task-2.json",
             make_pointer(task_id="task-2", delivery_sha=SHA_B,
                          status="submitted", attempt=1,
                          run_id="run-task-2-r1-1", submission=submitted)),
        ])
        with self.make_watcher(source) as watcher:
            summary = watcher.poll_once()
            watcher.poll_once()  # repeat: still nothing
        self.assertEqual(self.dispatched, [])
        self.assertEqual(len(summary["dispatched"]), 0)
        rows = self.ledger_rows()
        self.assertEqual([r["action"] for r in rows],
                         ["skipped_non_pending", "skipped_non_pending"])

    def test_attempt_without_not_started_proof_skipped(self):
        # attempt>=1 with no submission proof at all.
        p1 = make_pointer(attempt=1)
        # attempt>=1 with an incomplete proof (no evidence_ref).
        p2 = make_pointer(
            task_id="task-2", delivery_sha=SHA_B, attempt=2,
            submission={"state": "not_started",
                        "not_started_proof": {"attempt": 2,
                                              "verified_at": "2026-12-11T10:05:00Z"}},
        )
        source = FakeSource([("chatgpt-inbox/task-1.json", p1),
                             ("chatgpt-inbox/task-2.json", p2)])
        with self.make_watcher(source) as watcher:
            summary = watcher.poll_once()
        self.assertEqual(self.dispatched, [])
        # Rev2 F2: invalid pointers are skipped, never ledgered/consumed.
        self.assertEqual(self.ledger_rows(), [])
        self.assertTrue(all(
            entry["reason"].startswith("invalid_pointer")
            for entry in summary["skipped"]))

    def test_attempt_with_complete_not_started_proof_executes(self):
        # Authoritative proof format (channel/validate_pointer.py):
        # phase/attempt_id/evidence, attempt_id bound to run_id.
        pointer = make_pointer(
            attempt=1,
            run_id="run-prev-1",
            submission={"phase": "not_started",
                        "attempt_id": "run-prev-1",
                        "evidence": {
                            "kind": "claim_checkpoint",
                            "at": "2026-12-11T10:05:00Z",
                            "detail": "claim checkpoint; send not clicked",
                        }},
        )
        source = FakeSource([("chatgpt-inbox/task-1.json", pointer)])
        with self.make_watcher(source) as watcher:
            watcher.poll_once()
        self.assertEqual(len(self.dispatched), 1)
        self.assertEqual(self.dispatched[0]["run_id"], "run-task-1-r1-2")

    def test_multiple_pointers_serial_by_requested_at(self):
        # Deliberately listed newest-first; dispatch must follow requested_at.
        source = FakeSource([
            ("chatgpt-inbox/task-3.json",
             make_pointer(task_id="task-3", delivery_sha="d" * 40,
                          requested_at="2026-12-11T12:00:00Z")),
            ("chatgpt-inbox/task-1.json",
             make_pointer(task_id="task-1",
                          requested_at="2026-12-11T10:00:00Z")),
            ("chatgpt-inbox/task-2.json",
             make_pointer(task_id="task-2", delivery_sha=SHA_B,
                          requested_at="2026-12-11T11:00:00Z")),
        ])
        with self.make_watcher(source) as watcher:
            watcher.poll_once()
        self.assertEqual([p["task_id"] for p in self.dispatched],
                         ["task-1", "task-2", "task-3"])

    def test_dispatch_error_ledgered_and_never_auto_resent(self):
        calls = []

        def boom(pointer):
            calls.append(pointer)
            raise RuntimeError("runner exploded")

        source = FakeSource([("chatgpt-inbox/task-1.json", make_pointer())])
        with self.make_watcher(source, dispatch=boom) as watcher:
            summary = watcher.poll_once()
            self.assertEqual(len(summary["dispatched"]), 1)
            watcher.poll_once()
        # Restart with a now-healthy dispatch: still no automatic resend.
        with self.make_watcher(source) as watcher2:
            watcher2.poll_once()
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.dispatched, [])
        rows = self.ledger_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["action"], "dispatched")
        self.assertEqual(rows[0]["state"], "needs_manual")
        self.assertEqual(rows[0]["classification"], "dispatch_error")
        self.assertEqual(rows[0]["recovery_owner"], "operator")
        self.assertIn("runner exploded", rows[0]["outcome"])
        status = self.read_status()
        self.assertTrue(status["degraded"])
        self.assertEqual(status["failures"][0]["classification"],
                         "dispatch_error")

    def test_dry_run_discovers_and_ledgers_without_dispatch(self):
        source = FakeSource([("chatgpt-inbox/task-1.json", make_pointer())])
        with self.make_watcher(source, dispatch=None) as watcher:
            summary = watcher.poll_once()
            self.assertTrue(summary["dry_run"])
            self.assertEqual(summary["dispatched"], [])
        status = self.read_status()
        self.assertTrue(status["dry_run"])
        self.assertEqual(status["discovered_total"], 1)
        self.assertIsNone(status["last_dispatch"])
        rows = self.ledger_rows()
        self.assertEqual(rows[0]["action"], "dry_run")
        self.assertEqual(rows[0]["run_id"], "run-task-1-r1-1")

    def test_injected_decide_non_execute_skips(self):
        source = FakeSource([("chatgpt-inbox/task-1.json", make_pointer())])
        with self.make_watcher(source,
                               decide=lambda p: "SKIP:manual_hold") as watcher:
            watcher.poll_once()
        self.assertEqual(self.dispatched, [])
        self.assertEqual(self.ledger_rows()[0]["action"], "skipped_decide")

    def test_new_round_same_task_is_new_key(self):
        source = FakeSource([("chatgpt-inbox/task-1.json", make_pointer())])
        with self.make_watcher(source) as watcher:
            watcher.poll_once()
            source.pointers = [("chatgpt-inbox/task-1.json",
                                make_pointer(review_round=2,
                                             delivery_sha=SHA_B))]
            watcher.poll_once()
        self.assertEqual([p["run_id"] for p in self.dispatched],
                         ["run-task-1-r1-1", "run-task-1-r2-1"])


class TestDecideAndRunId(unittest.TestCase):
    def test_default_decide_fail_closed(self):
        self.assertEqual(default_decide(make_pointer()), "EXECUTE")
        self.assertTrue(default_decide(
            make_pointer(delivery_sha="not-hex")).startswith("SKIP"))
        self.assertTrue(default_decide(
            make_pointer(attempt=-1)).startswith("SKIP"))
        self.assertTrue(default_decide(
            make_pointer(attempt=True)).startswith("SKIP"))
        self.assertTrue(default_decide(make_pointer(
            submission={"state": "submitted"})).startswith("SKIP"))
        self.assertTrue(default_decide(
            make_pointer(status="failed")).startswith("SKIP"))

    def test_run_id_format_and_truncation(self):
        self.assertEqual(make_run_id(make_pointer()), "run-task-1-r1-1")
        long_id = make_run_id(make_pointer(task_id="x" * 200, review_round=12,
                                           attempt=3))
        self.assertLessEqual(len(long_id), 64)
        self.assertTrue(long_id.startswith("run-"))
        self.assertTrue(long_id.endswith("-r12-4"))
        weird = make_run_id(make_pointer(task_id="a/b c:d"))
        self.assertRegex(weird, r"^[A-Za-z0-9._-]+$")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class TestGitHubPointerSource(unittest.TestCase):
    def test_reads_pointers_at_fixed_head_sha(self):
        requested = []

        def opener(request, timeout=None):
            url = request.full_url
            requested.append(url)
            self.assertEqual(request.headers.get("User-agent"),
                             "amos-zero-cost-watcher/1.0 (+stdlib urllib)")
            if "/branches/master" in url:
                return FakeResponse(json.dumps(
                    {"commit": {"sha": HEAD}}).encode())
            if "/contents/chatgpt-inbox?ref=master" in url:
                return FakeResponse(json.dumps([
                    {"name": "task-1.json", "path": "chatgpt-inbox/task-1.json",
                     "type": "file"},
                    {"name": "README.md", "path": "chatgpt-inbox/README.md",
                     "type": "file"},
                ]).encode())
            if url == (f"https://raw.githubusercontent.com/o/r/{HEAD}/"
                       "chatgpt-inbox/task-1.json"):
                return FakeResponse(json.dumps(make_pointer()).encode())
            raise AssertionError(f"unexpected URL {url}")

        source = GitHubPointerSource("o", "r", opener=opener)
        self.assertEqual(source.head_sha(), HEAD)
        pointers = source.list_pointers()
        self.assertEqual(len(pointers), 1)
        self.assertEqual(pointers[0][0], "chatgpt-inbox/task-1.json")
        self.assertEqual(pointers[0][1]["task_id"], "task-1")
        # Pointer content was pinned to the fixed SHA, not the branch.
        self.assertTrue(any(f"/{HEAD}/" in u for u in requested))

    def test_missing_inbox_is_empty_and_network_error_raises(self):
        def opener_404(request, timeout=None):
            if "/branches/master" in request.full_url:
                return FakeResponse(json.dumps(
                    {"commit": {"sha": HEAD}}).encode())
            raise urllib.error.HTTPError(request.full_url, 404, "nf",
                                         hdrs=None, fp=None)

        source = GitHubPointerSource("o", "r", opener=opener_404)
        self.assertEqual(source.list_pointers(), [])

        def opener_down(request, timeout=None):
            raise urllib.error.URLError("connection refused")

        source = GitHubPointerSource("o", "r", opener=opener_down)
        with self.assertRaises(NetworkUnavailable):
            source.head_sha()


def run_git(cwd, *args):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    proc = subprocess.run(["git", "-C", str(cwd), *args],
                          capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout.strip()


def make_origin_repo(root):
    """Temp origin repo with one good pointer, plus files that must be
    skipped (bad JSON, non-object JSON, non-JSON, nested JSON)."""
    origin = Path(root) / "origin"
    inbox = origin / "chatgpt-inbox"
    (inbox / "sub").mkdir(parents=True)
    (inbox / "task-1.json").write_text(json.dumps(make_pointer()))
    (inbox / "bad.json").write_text("{not json")
    (inbox / "list.json").write_text("[1, 2]")
    (inbox / "README.md").write_text("not a pointer")
    (inbox / "sub" / "nested.json").write_text(
        json.dumps(make_pointer(task_id="nested")))
    (origin / "other.json").write_text(json.dumps(make_pointer()))
    subprocess.run(["git", "init", "-q", "-b", "master", str(origin)],
                   check=True, capture_output=True)
    run_git(origin, "config", "user.email", "t@example.com")
    run_git(origin, "config", "user.name", "t")
    run_git(origin, "config", "commit.gpgsign", "false")
    run_git(origin, "add", "-A")
    run_git(origin, "commit", "-qm", "c1")
    return origin, run_git(origin, "rev-parse", "HEAD")


class TestGitPointerSource(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.origin, self.sha1 = make_origin_repo(self.root)
        self.bare = self.root / "bare.git"

    def tearDown(self):
        self._tmp.cleanup()

    def test_clones_bare_lists_pointers_skips_bad_files(self):
        source = GitPointerSource(str(self.origin), self.bare)
        self.assertEqual(source.head_sha(), self.sha1)
        pointers = source.list_pointers()
        self.assertEqual(
            [(item[0], item[1]["task_id"]) for item in pointers],
            [("chatgpt-inbox/task-1.json", "task-1")])
        # Raw bytes ride along for the validator size limit (Rev2 F2).
        self.assertIn(b'"task-1"', pointers[0][2])
        self.assertEqual(
            run_git(self.bare, "rev-parse", "--is-bare-repository"),
            "true")

    def test_fetches_new_commit_into_existing_clone(self):
        source = GitPointerSource(str(self.origin), self.bare)
        self.assertEqual(source.head_sha(), self.sha1)
        source.list_pointers()
        (self.origin / "chatgpt-inbox" / "task-2.json").write_text(
            json.dumps(make_pointer(task_id="task-2")))
        run_git(self.origin, "add", "-A")
        run_git(self.origin, "commit", "-qm", "c2")
        sha2 = run_git(self.origin, "rev-parse", "HEAD")
        self.assertNotEqual(sha2, self.sha1)
        self.assertEqual(source.head_sha(), sha2)
        task_ids = [item[1]["task_id"]
                    for item in source.list_pointers()]
        self.assertEqual(task_ids, ["task-1", "task-2"])

    def test_missing_inbox_is_empty(self):
        empty = self.root / "empty-origin"
        empty.mkdir()
        (empty / "README.md").write_text("x")
        subprocess.run(["git", "init", "-q", "-b", "master", str(empty)],
                       check=True, capture_output=True)
        run_git(empty, "config", "user.email", "t@example.com")
        run_git(empty, "config", "user.name", "t")
        run_git(empty, "config", "commit.gpgsign", "false")
        run_git(empty, "add", "-A")
        run_git(empty, "commit", "-qm", "c1")
        source = GitPointerSource(str(empty), self.root / "empty.git")
        self.assertEqual(source.list_pointers(), [])

    def test_clone_and_fetch_failure_is_offline(self):
        missing = str(self.root / "no-such-repo")
        source = GitPointerSource(missing, self.root / "never.git")
        with self.assertRaises(NetworkUnavailable):
            source.head_sha()
        # Partial clone must not be left behind to poison retries.
        self.assertFalse((self.root / "never.git").exists())
        # Existing clone + now-unreachable URL: fetch failure offline.
        GitPointerSource(str(self.origin), self.bare).head_sha()
        source = GitPointerSource(missing, self.bare)
        with self.assertRaises(NetworkUnavailable):
            source.head_sha()
        with self.assertRaises(NetworkUnavailable):
            source.list_pointers()

    def test_cli_git_source_without_owner_repo(self):
        db = self.root / "state.db"
        status = self.root / "status.json"
        rc = watcher_auto.main([
            "--once", "--git-url", str(self.origin),
            "--git-dir", str(self.bare),
            "--state-db", str(db), "--status", str(status)])
        self.assertEqual(rc, 0)
        self.assertEqual(
            json.loads(status.read_text())["state"], "online")
        self.assertEqual(
            json.loads(status.read_text())["last_head"], self.sha1)

    def test_cli_requires_a_source(self):
        with self.assertRaises(SystemExit):
            watcher_auto.main([
                "--state-db", "x.db", "--status", "s.json"])
        with self.assertRaises(SystemExit):
            watcher_auto.main([
                "--git-url", str(self.origin),
                "--state-db", "x.db", "--status", "s.json"])
        with self.assertRaises(SystemExit):
            watcher_auto.main([
                "--owner", "o",
                "--state-db", "x.db", "--status", "s.json"])


def authoritative_proof(run_id="run-prev-1"):
    return {"phase": "not_started", "attempt_id": run_id,
            "evidence": {"kind": "claim_checkpoint",
                         "at": "2026-12-11T10:05:00Z",
                         "detail": "claim checkpoint; send not clicked"}}


class TestAuthoritativeDecide(WatcherTestCase):
    def test_attempt_ge1_without_complete_proof_skips(self):
        # No proof at all.
        self.assertTrue(authoritative_decide(
            make_pointer(attempt=1)).startswith("SKIP"))
        # Legacy (non-authoritative) proof shape must not pass.
        legacy = make_pointer(
            attempt=1,
            submission={"state": "not_started",
                        "not_started_proof": {
                            "attempt": 1,
                            "verified_at": "2026-12-11T10:05:00Z",
                            "evidence_ref": "ledger:x"}})
        self.assertTrue(authoritative_decide(legacy).startswith("SKIP"))
        # Proof bound to a different run_id.
        misbound = make_pointer(attempt=1, run_id="run-other",
                                submission=authoritative_proof())
        self.assertTrue(authoritative_decide(misbound).startswith("SKIP"))
        # Incomplete evidence (missing detail).
        incomplete = make_pointer(attempt=1, run_id="run-prev-1",
                                  submission=authoritative_proof())
        del incomplete["submission"]["evidence"]["detail"]
        self.assertTrue(authoritative_decide(incomplete).startswith("SKIP"))

    def test_attempt_ge1_with_complete_proof_executes(self):
        pointer = make_pointer(attempt=1, run_id="run-prev-1",
                               submission=authoritative_proof())
        self.assertEqual(authoritative_decide(pointer), "EXECUTE")
        self.assertEqual(authoritative_decide(make_pointer()), "EXECUTE")

    def test_seen_key_is_skip_replay(self):
        pointer = make_pointer()
        key = (pointer["task_id"], pointer["delivery_sha"],
               pointer["review_round"])
        self.assertEqual(authoritative_decide(pointer, {key}),
                         "SKIP_REPLAY")

    def test_missing_validate_pointer_fails_closed(self):
        original = watcher_auto._validate_pointer_candidates
        watcher_auto._validate_pointer_candidates = lambda: []
        try:
            # Even a clean attempt=0 pointer must SKIP, never fall back
            # to the legacy default_decide EXECUTE.
            self.assertEqual(authoritative_decide(make_pointer()),
                             "SKIP:validate_pointer_unavailable")
            source = FakeSource([("chatgpt-inbox/task-1.json",
                                  make_pointer())])
            with self.make_watcher(source) as watcher:
                watcher.poll_once()
            self.assertEqual(self.dispatched, [])
            # Not ledgered: once the validator is back the pointer can
            # still execute under the same key.
            self.assertEqual(self.ledger_rows(), [])
            self.assertTrue(self.read_status()["degraded"])
        finally:
            watcher_auto._validate_pointer_candidates = original

    def test_watcher_default_decide_is_authoritative_not_legacy(self):
        # Legacy proof would EXECUTE under default_decide; the watcher
        # default (authoritative) must skip it.
        legacy = make_pointer(
            attempt=1,
            submission={"state": "not_started",
                        "not_started_proof": {
                            "attempt": 1,
                            "verified_at": "2026-12-11T10:05:00Z",
                            "evidence_ref": "ledger:x"}})
        self.assertEqual(default_decide(legacy), "EXECUTE")
        source = FakeSource([("chatgpt-inbox/task-1.json", legacy)])
        with self.make_watcher(source) as watcher:
            watcher.poll_once()
        self.assertEqual(self.dispatched, [])


class TestRunnerDispatch(unittest.TestCase):
    def pointer(self):
        return make_pointer(
            task_id="task-9", review_round=2, attempt=1,
            artifact_refs=["REVIEWS/SOME_DELIVERY.md"],
            run_id="run-task-9-r2-2")

    def test_build_pointer_text_protocol(self):
        text = build_pointer_text(self.pointer())
        for needle in ("task-9", SHA_A, "review_round=2",
                       "run-task-9-r2-2", "REVIEWS/SOME_DELIVERY.md",
                       "REVIEWS/task-9-r2-run-task-9-r2-2.md",
                       "task_id: task-9", f"delivery_sha: {SHA_A}",
                       "review_round: 2", "run_id: run-task-9-r2-2",
                       "verdict: <PASS|REVISE|NEEDS REVISION|FAIL|BLOCKED>",
                       "next_action:",
                       "review(task-9): r2 <verdict> run run-task-9-r2-2",
                       "chatgpt-inbox/task-9.json", 'status="replied"',
                       'result_ref="REVIEWS/task-9-r2-run-task-9-r2-2.md"',
                       "review_commit_sha", '"phase": "submitted"',
                       '"attempt_id": "run-task-9-r2-2"',
                       '"kind": "ui_confirmed"', "attempt=2",
                       "updated_at"):
            self.assertIn(needle, text)

    def test_runner_dispatch_argv_and_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "fake_runner.py"
            fake.write_text(
                "import json, sys\n"
                "print(json.dumps(sys.argv[1:]))\n")
            dispatch = make_runner_dispatch(
                str(fake), "https://chatgpt.com/c/example")
            result = dispatch(self.pointer())
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(result["status"], "ok")
        argv = json.loads(result["stdout_tail"])
        self.assertEqual(argv[0:2], ["--task-id", "task-9"])
        pairs = dict(zip(argv[::2], argv[1::2]))
        self.assertEqual(pairs["--delivery-sha"], SHA_A)
        self.assertEqual(pairs["--review-round"], "2")
        self.assertEqual(pairs["--run-id"], "run-task-9-r2-2")
        self.assertEqual(pairs["--url"], "https://chatgpt.com/c/example")
        self.assertEqual(pairs["--result-ref"],
                         "REVIEWS/task-9-r2-run-task-9-r2-2.md")
        self.assertIn("task_id=task-9", pairs["--text"])

    def test_runner_dispatch_nonzero_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "fake_runner.py"
            fake.write_text("import sys; print('boom'); sys.exit(7)\n")
            result = make_runner_dispatch(str(fake), "u")(self.pointer())
        self.assertEqual(result["returncode"], 7)
        self.assertEqual(result["status"], "failed")
        self.assertIn("boom", result["stdout_tail"])
        with self.assertRaises(ValueError):
            make_runner_dispatch("", "u")
        with self.assertRaises(ValueError):
            make_runner_dispatch("runner_p2.py", "")

    def test_cli_runner_and_dispatch_cmd_mutually_exclusive(self):
        with self.assertRaises(SystemExit):
            watcher_auto.main([
                "--owner", "o", "--repo", "r", "--state-db", "x.db",
                "--status", "s.json", "--dispatch-cmd", "true",
                "--runner-path", "runner_p2.py",
                "--runner-url", "https://chatgpt.com/c/example"])
        with self.assertRaises(SystemExit):
            watcher_auto.main([
                "--owner", "o", "--repo", "r", "--state-db", "x.db",
                "--status", "s.json", "--runner-path", "runner_p2.py"])


if __name__ == "__main__":
    unittest.main()
