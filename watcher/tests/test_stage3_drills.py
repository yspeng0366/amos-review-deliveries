#!/usr/bin/env python3
"""Stage 3 zero-cost fault drills (NEXT_STAGE_TASKBOOK_20261211 Stage 3).

Deterministic, offline, fake sources only -- no network, no production,
no credentials. Each drill class maps to one taskbook item and asserts
expected vs actual with side-effect counts (dispatches / commits), so
"recovery without duplicate submission or silent loss" is machine
checkable rather than narrated.

Drills:
  1. runner restart (incl. crash mid-dispatch, same run_id recovery)
  2. short network outage / recovery (multi-round, partial failure)
  3. old pointer replay (stale round after newer round claimed)
  4. duplicate delivery (same batch, repeated polls)
  5. readback timeout (real TimeoutError / TimeoutExpired triggers)
  6. malformed receipt (syntax-level header damage, fail closed)
  7. commit/readback interruption (committer crash, idempotent retry)

Run: python3 -m pytest watcher/tests/test_stage3_drills.py -q
"""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))          # watcher/
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "channel"))

import readback_auto
import watcher_auto
from readback_auto import (
    GitHubReadbackSource, GitReadbackSource, NetworkUnavailable as RBNet,
    ReadbackPoller, ReadbackSource, ResultMissing,
    parse_result_header, validate_pointer_against_header,
)
from validate_pointer import decide_action
from watcher_auto import (
    NetworkUnavailable, PointerSource, ResidentWatcher,
    classify_dispatch_result,
)

SHA_A, SHA_B, HEAD = "a" * 40, "b" * 40, "c" * 40
NOW = 1_800_000_000.0


def pending_pointer(task_id="stage3-task", delivery_sha=SHA_A, review_round=1,
                    requested_at="2026-12-11T10:00:00Z", **extra):
    p = {
        "schema_version": "1.1", "task_id": task_id,
        "delivery_sha": delivery_sha, "review_round": review_round,
        "artifact_refs": ["parallel/STAGE3_ZERO_COST_FAULT_DRILL_REPORT.md"],
        "requested_at": requested_at, "updated_at": requested_at,
        "status": "pending", "run_id": None, "result_ref": None,
        "review_commit_sha": None, "attempt": 0, "submission": None,
        "last_error": None,
    }
    p.update(extra)
    return p


def replied_pointer(**over):
    p = {
        "schema_version": "1.1", "task_id": "stage3-task",
        "delivery_sha": SHA_A, "review_round": 1,
        "artifact_refs": ["REVIEWS/stage3-task-r1-run-s3-1.md"],
        "requested_at": "2026-12-11T10:00:00Z", "status": "replied",
        "run_id": "run-s3-1",
        "result_ref": "REVIEWS/stage3-task-r1-run-s3-1.md",
        "review_commit_sha": SHA_B, "attempt": 1,
        "submission": {"phase": "submitted", "attempt_id": "run-s3-1",
                       "evidence": {"kind": "ui_confirmed",
                                    "at": "2026-12-11T10:01:00Z",
                                    "detail": "UI accepted"}},
        "last_error": None, "updated_at": "2026-12-11T10:02:00Z",
    }
    p.update(over)
    return p


def result_text(**over):
    fields = {"task_id": "stage3-task", "delivery_sha": SHA_A,
              "review_round": "1", "run_id": "run-s3-1",
              "verdict": "PASS", "next_action": "await stage4 authorization"}
    fields.update(over)
    return "\n".join(f"{k}: {v}" for k, v in fields.items()
                     if v is not None) + "\n\nbody\n"


class FakePointerSource(PointerSource):
    def __init__(self, pointers=()):
        self.pointers = list(pointers)
        self.offline_polls = 0      # head_sha raises this many times
        self.list_fail_polls = 0    # head ok, list raises (partial)

    def head_sha(self):
        if self.offline_polls:
            self.offline_polls -= 1
            raise NetworkUnavailable("drill offline")
        return HEAD

    def list_pointers(self):
        if self.list_fail_polls:
            self.list_fail_polls -= 1
            raise NetworkUnavailable("drill list offline")
        return [(path, json.loads(json.dumps(p)))
                for path, p in self.pointers]


class FakeReadbackSource(ReadbackSource):
    def __init__(self, pointers=None, text=None):
        self.pointers = pointers if pointers is not None else [replied_pointer()]
        self.text = text if text is not None else result_text()
        self.fetch_exc = None       # exception instance to raise on fetch
        self.ancestor_exc = None
        self.fetch_calls = 0

    def list_pointers(self):
        return [dict(p) for p in self.pointers]

    def is_ancestor(self, sha):
        if self.ancestor_exc:
            raise self.ancestor_exc
        return sha == SHA_B

    def fetch_result(self, sha, ref):
        self.fetch_calls += 1
        if self.fetch_exc:
            raise self.fetch_exc
        return self.text


class DrillCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db, self.status = root / "state.db", root / "status.json"
        self.rb_db = root / "readback.db"
        self.dispatched = []

    def tearDown(self):
        self._tmp.cleanup()

    def dispatch_ok(self, pointer):
        self.dispatched.append(pointer)
        return {"status": "submitted", "run_id": pointer["run_id"]}

    def watcher(self, source, dispatch="ok", **kw):
        if dispatch == "ok":
            dispatch = self.dispatch_ok
        return ResidentWatcher(source, self.db, self.status,
                               dispatch=dispatch, **kw)

    def ledger(self):
        conn = sqlite3.connect(str(self.db)); conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM discovered ORDER BY task_id, review_round")]
        finally:
            conn.close()


class Drill1RunnerRestart(DrillCase):
    """Expected: restart never re-dispatches a claimed pointer; a crash
    mid-dispatch recovers with the SAME run_id (idempotent target) or
    parks in needs_manual (non-idempotent), never a second identity."""

    def test_restart_no_redispatch(self):
        src = FakePointerSource([("chatgpt-inbox/x.json", pending_pointer())])
        w = self.watcher(src); s1 = w.poll_once(); w.close()
        self.assertEqual(len(s1["dispatched"]), 1)
        run_id = self.dispatched[0]["run_id"]
        w2 = self.watcher(src); s2 = w2.poll_once(); w2.close()
        self.assertEqual(s2["dispatched"], [])
        self.assertEqual(len(self.dispatched), 1)          # side effects = 1
        self.assertEqual(self.ledger()[0]["run_id"], run_id)

    def test_crash_mid_dispatch_recovers_same_run_id(self):
        src = FakePointerSource([("chatgpt-inbox/x.json", pending_pointer())])

        def crash(pointer):
            self.dispatched.append(pointer)
            raise KeyboardInterrupt("simulated process death")

        w = self.watcher(src, dispatch=crash, dispatch_idempotent=True)
        with self.assertRaises(KeyboardInterrupt):
            w.poll_once()
        w.close()
        self.assertEqual(self.ledger()[0]["state"], "dispatching")
        first_run = self.dispatched[0]["run_id"]
        # Runner ledger arbitrates: already claimed -> safe_duplicate.
        def arbitrate(pointer):
            self.dispatched.append(pointer)
            return {"runner_result": "skipped_no_claim",
                    "run_id": pointer["run_id"]}
        w2 = self.watcher(src, dispatch=arbitrate, dispatch_idempotent=True)
        s = w2.poll_once(); w2.close()
        self.assertEqual(self.dispatched[1]["run_id"], first_run)  # identity kept
        self.assertEqual(s["dispatched"][0]["classification"], "safe_duplicate")
        self.assertEqual(self.ledger()[0]["state"], "runner_claimed")

    def test_crash_non_idempotent_parks_needs_manual(self):
        src = FakePointerSource([("chatgpt-inbox/x.json", pending_pointer())])
        def crash(pointer):
            raise KeyboardInterrupt("death")
        w = self.watcher(src, dispatch=crash)  # not idempotent
        with self.assertRaises(KeyboardInterrupt):
            w.poll_once()
        w.close()
        w2 = self.watcher(src)  # dispatch_ok must NOT be called
        s = w2.poll_once(); w2.close()
        self.assertEqual(self.dispatched, [])
        self.assertEqual(s["skipped"][0]["reason"], "uncertain_dispatch")
        self.assertEqual(self.ledger()[0]["state"], "needs_manual")


class Drill2NetworkOutage(DrillCase):
    """Expected: offline polls dispatch nothing and lose nothing; after
    recovery the pointer dispatches exactly once. Partial failure
    (head ok, list fails) behaves the same."""

    def test_multi_round_outage_then_recovery(self):
        src = FakePointerSource([("chatgpt-inbox/x.json", pending_pointer())])
        src.offline_polls = 3
        w = self.watcher(src)
        for _ in range(3):
            s = w.poll_once()
            self.assertEqual(s["state"], "offline")
            self.assertEqual(s["dispatched"], [])
        s = w.poll_once(); w.close()
        self.assertEqual(s["state"], "online")
        self.assertEqual(len(self.dispatched), 1)

    def test_partial_failure_head_ok_list_fails(self):
        src = FakePointerSource([("chatgpt-inbox/x.json", pending_pointer())])
        src.list_fail_polls = 2
        w = self.watcher(src)
        self.assertEqual(w.poll_once()["state"], "offline")
        self.assertEqual(w.poll_once()["state"], "offline")
        self.assertEqual(len(w.poll_once()["dispatched"]), 1)
        w.close()
        self.assertEqual(len(self.dispatched), 1)

    def test_pointer_advanced_during_outage_not_dispatched(self):
        # While offline the pointer was claimed elsewhere (status moved
        # past pending): recovery must not submit it a second time.
        p = pending_pointer(status="committed", attempt=1, run_id="run-x",
                            result_ref="REVIEWS/stage3-task-r1-run-x.md",
                            review_commit_sha=SHA_B,
                            submission={"phase": "submitted",
                                        "attempt_id": "run-x",
                                        "evidence": {"kind": "ui_confirmed",
                                                     "at": "2026-12-11T10:01:00Z",
                                                     "detail": "UI accepted"}})
        src = FakePointerSource([("chatgpt-inbox/x.json", p)])
        src.offline_polls = 1
        w = self.watcher(src)
        self.assertEqual(w.poll_once()["state"], "offline")
        s = w.poll_once(); w.close()
        self.assertEqual(s["dispatched"], [])
        self.assertEqual(self.dispatched, [])


class Drill3OldPointerReplay(DrillCase):
    """Expected: an older review_round re-delivered after a newer round
    was claimed is SKIP_REPLAY (stale), never EXECUTE. Regression for
    the pre-Stage3 gap where decide_action returned EXECUTE here."""

    def test_decide_action_stale_round(self):
        seen = {("stage3-task", SHA_B, 2)}
        self.assertEqual(decide_action(pending_pointer(review_round=1), seen),
                         "SKIP_REPLAY")
        # Same task, newer round than seen: still executable.
        self.assertEqual(
            decide_action(pending_pointer(review_round=3, delivery_sha=SHA_B),
                          seen), "EXECUTE")
        # Different task unaffected.
        self.assertEqual(
            decide_action(pending_pointer(task_id="other", review_round=1),
                          seen), "EXECUTE")

    def test_watcher_stale_replay_not_dispatched(self):
        r2 = pending_pointer(review_round=2, delivery_sha=SHA_B,
                             requested_at="2026-12-11T10:00:00Z")
        src = FakePointerSource([("chatgpt-inbox/x.json", r2)])
        w = self.watcher(src); w.poll_once()
        self.assertEqual(len(self.dispatched), 1)
        # r1 replay arrives later (newer requested_at, older round).
        r1 = pending_pointer(review_round=1, delivery_sha=SHA_A,
                             requested_at="2026-12-11T11:00:00Z")
        src.pointers = [("chatgpt-inbox/x.json", r2),
                        ("chatgpt-inbox/x-r1.json", r1)]
        s = w.poll_once(); w.close()
        self.assertEqual(len(self.dispatched), 1)  # no second side effect
        reasons = [x.get("reason", "") for x in s["skipped"]]
        self.assertTrue(any("SKIP_REPLAY" in r for r in reasons), reasons)


class Drill4DuplicateDelivery(DrillCase):
    """Expected: duplicate entries in one batch and repeated polls
    dispatch exactly once."""

    def test_same_batch_duplicate_entries(self):
        p = pending_pointer()
        src = FakePointerSource([("chatgpt-inbox/x.json", p),
                                 ("chatgpt-inbox/x-copy.json", dict(p))])
        w = self.watcher(src); s = w.poll_once(); w.close()
        self.assertEqual(len(s["dispatched"]), 1)
        self.assertEqual(len(self.dispatched), 1)

    def test_repeated_polls(self):
        src = FakePointerSource([("chatgpt-inbox/x.json", pending_pointer())])
        w = self.watcher(src)
        for _ in range(5):
            w.poll_once()
        w.close()
        self.assertEqual(len(self.dispatched), 1)
        self.assertEqual(len(self.ledger()), 1)


class Drill5ReadbackTimeout(DrillCase):
    """Expected: real timeout exceptions (not generic network errors)
    map to NetworkUnavailable / pending_retry -- BLOCKED/NOT ACCEPTED
    semantics, never inferred success, never a commit."""

    def test_github_source_timeout_error(self):
        src = GitHubReadbackSource("owner","repo")
        with mock.patch.object(src, "_opener",
                               side_effect=TimeoutError("read timed out")):
            with self.assertRaises(RBNet):
                src.fetch_result(SHA_B, "REVIEWS/x.md")

    def test_git_source_timeout_expired(self):
        src = GitReadbackSource(self._tmp.name)
        with mock.patch.object(
                subprocess, "run",
                side_effect=subprocess.TimeoutExpired(cmd="git", timeout=5)):
            with self.assertRaises(RBNet):
                src.is_ancestor(SHA_B)

    def test_watcher_github_source_timeout(self):
        src = watcher_auto.GitHubPointerSource("owner","repo")
        with mock.patch.object(src, "_opener",
                               side_effect=TimeoutError("read timed out")):
            with self.assertRaises(NetworkUnavailable):
                src.head_sha()

    def test_poller_timeout_is_pending_retry_not_commit(self):
        commits = []
        src = FakeReadbackSource()
        src.fetch_exc = RBNet("fetch_result timed out")
        poller = ReadbackPoller(src, self.rb_db,
                                committer=lambda p: commits.append(p),
                                now_fn=lambda: NOW)
        s = poller.poll_once()
        self.assertEqual(s.committed, 0)
        self.assertEqual(s.pending_retry, 1)
        self.assertTrue(s.offline)
        self.assertEqual(commits, [])
        # Recovery: timeout clears, exact identity commits once.
        src.fetch_exc = None
        s2 = poller.poll_once()
        self.assertEqual(s2.committed, 1)
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["run_id"], "run-s3-1")
        self.assertEqual(commits[0]["verdict"], "PASS")

    def test_dispatch_timeout_classification(self):
        v = classify_dispatch_result({"status": "timeout"},
                                     dispatch_idempotent=False)
        self.assertEqual(v["state"], "needs_manual")
        self.assertFalse(v["retryable"])
        v2 = classify_dispatch_result({"status": "timeout"},
                                      dispatch_idempotent=True)
        self.assertEqual(v2["state"], "retryable")


class Drill6MalformedReceipt(DrillCase):
    """Expected: syntax-damaged receipts fail closed as result_mismatch
    (terminal), never commit; a corrected receipt under a NEW identity
    is required -- same identity stays terminal."""

    def _poll(self, text, committer=None):
        src = FakeReadbackSource(text=text)
        poller = ReadbackPoller(src, self.rb_db, committer=committer,
                                now_fn=lambda: NOW)
        return poller.poll_once()

    def test_duplicate_header_field(self):
        text = result_text() + ""
        text = text.replace("verdict: PASS", "verdict: PASS\nverdict: BLOCKED")
        commits = []
        s = self._poll(text, committer=lambda p: commits.append(p))
        self.assertEqual(s.mismatches, 1)
        self.assertIn("duplicate_header_field:verdict", s.details[0]["detail"])
        self.assertEqual(commits, [])

    def test_empty_and_body_only_receipt(self):
        for text in ("", "no header here\nverdict mentioned in body\n"):
            with self.subTest(text=text[:10]):
                self.setUp()
                s = self._poll(text, committer=lambda p: "committed")
                self.assertEqual(s.mismatches, 1)
                self.assertEqual(s.committed, 0)
                self.tearDown()

    def test_header_beyond_12_lines_not_seen(self):
        filler = "\n".join(f"note {i}" for i in range(12))
        text = filler + "\n" + result_text()
        header, _ = parse_result_header(text)
        self.assertNotIn("verdict", header)
        s = self._poll(text, committer=lambda p: "committed")
        self.assertEqual(s.mismatches, 1)

    def test_non_numeric_round_and_bad_verdict(self):
        for over in ({"review_round": "one"}, {"verdict": "MAYBE"},
                     {"run_id": "run-other"}, {"delivery_sha": SHA_B}):
            with self.subTest(over=over):
                self.setUp()
                s = self._poll(result_text(**over),
                               committer=lambda p: "committed")
                self.assertEqual(s.mismatches, 1)
                self.assertEqual(s.committed, 0)
                self.tearDown()

    def test_mismatch_terminal_same_identity(self):
        commits = []
        s1 = self._poll(result_text(verdict="MAYBE"),
                        committer=lambda p: commits.append(p))
        self.assertEqual(s1.mismatches, 1)
        # Corrected text, same identity: still terminal, no commit.
        s2 = self._poll(result_text(),
                        committer=lambda p: commits.append(p))
        self.assertEqual(s2.committed, 0)
        self.assertEqual(s2.skipped_terminal, 1)
        self.assertEqual(commits, [])


class Drill7CommitInterruption(DrillCase):
    """Expected: committer crash/interruption leaves commit_pending /
    commit_error (retryable, NOT ACCEPTED); retry with the idempotent
    committer commits exactly once, identity fields exact."""

    def test_committer_crash_then_retry_once(self):
        calls, committed = [], set()
        def committer(p):
            calls.append(p["run_id"])
            if len(calls) == 1:
                raise RuntimeError("push interrupted")
            if p["run_id"] in committed:
                return "already"
            committed.add(p["run_id"])
            return "committed"
        poller = ReadbackPoller(FakeReadbackSource(), self.rb_db,
                                committer=committer, now_fn=lambda: NOW)
        s1 = poller.poll_once()
        self.assertEqual((s1.committed, s1.commit_errors), (0, 1))
        s2 = poller.poll_once()
        self.assertEqual(s2.committed, 1)
        s3 = poller.poll_once()  # terminal: no further committer calls
        self.assertEqual(s3.skipped_terminal, 1)
        self.assertEqual(calls, ["run-s3-1", "run-s3-1"])
        self.assertEqual(committed, {"run-s3-1"})

    def test_crash_after_commit_before_ledger_already(self):
        # Commit landed remotely but ledger write was lost: row stuck at
        # commit_pending; idempotent committer returns "already".
        poller = ReadbackPoller(FakeReadbackSource(), self.rb_db,
                                committer=lambda p: "already",
                                now_fn=lambda: NOW)
        poller._record(replied_pointer(), "commit_pending",
                       verdict="PASS", detail="committer_attempt",
                       increment_attempts=True)
        s = poller.poll_once()
        self.assertEqual(s.committed, 1)
        self.assertEqual(s.already_committed, 1)

    def test_readback_restart_no_double_commit(self):
        commits = []
        def committer(p):
            commits.append(p["run_id"])
            return "committed"
        p1 = ReadbackPoller(FakeReadbackSource(), self.rb_db,
                            committer=committer, now_fn=lambda: NOW)
        self.assertEqual(p1.poll_once().committed, 1)
        p2 = ReadbackPoller(FakeReadbackSource(), self.rb_db,
                            committer=committer, now_fn=lambda: NOW)
        s = p2.poll_once()
        self.assertEqual(s.committed, 0)
        self.assertEqual(commits, ["run-s3-1"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
