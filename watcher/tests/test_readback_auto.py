#!/usr/bin/env python3
"""Tests for watcher/readback_auto.py. Fake source / fake opener only:
no network, no deliveries repo.  Run: python3 -m unittest discover
-s watcher/tests -p test_readback_auto.py -v  (from repo root)"""

import base64
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import readback_auto
from readback_auto import (
    GitHubReadbackSource,
    GitReadbackSource,
    NetworkUnavailable,
    ReadbackPoller,
    ReadbackSource,
    ResultMissing,
    main,
)

NOW = 1_800_000_000.0
DELIVERY_SHA = "a" * 40
REVIEW_SHA = "b" * 40


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def make_pointer(**overrides):
    """A complete, valid v1.1 replied pointer (F3: readback must run the
    authoritative validator, so fixtures carry the full contract)."""
    pointer = {
        "schema_version": "1.1",
        "task_id": "T-1",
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


def make_result(**overrides):
    fields = {
        "task_id": "T-1",
        "delivery_sha": DELIVERY_SHA,
        "review_round": "2",
        "run_id": "run42",
        "verdict": "PASS",
        "next_action": "proceed to next phase",
    }
    fields.update(overrides)
    lines = [f"{k}: {v}" for k, v in fields.items() if v is not None]
    return "\n".join(lines) + "\n\nbody text\n"


class FakeSource(ReadbackSource):
    def __init__(self, pointers=None, results=None, ancestors=None):
        self.pointers = pointers if pointers is not None else [make_pointer()]
        self.results = results if results is not None else {
            (REVIEW_SHA, "REVIEWS/T-1-r2-run42.md"): make_result()
        }
        self.ancestors = ancestors if ancestors is not None else {REVIEW_SHA}
        self.list_failures = 0
        self.fetch_failures = 0
        self.ancestor_failures = 0
        self.fetch_calls = 0

    def list_pointers(self):
        if self.list_failures:
            self.list_failures -= 1
            raise NetworkUnavailable("list down")
        return [dict(p) for p in self.pointers]

    def fetch_result(self, review_commit_sha, result_ref):
        self.fetch_calls += 1
        if self.fetch_failures:
            self.fetch_failures -= 1
            raise NetworkUnavailable("fetch down")
        key = (review_commit_sha, result_ref)
        if key not in self.results:
            raise ResultMissing(result_ref)
        return self.results[key]

    def is_ancestor(self, sha):
        if self.ancestor_failures:
            self.ancestor_failures -= 1
            raise NetworkUnavailable("compare down")
        return sha in self.ancestors


class FakeCommitter:
    """Idempotent committer double: second call for same task -> 'already'."""

    def __init__(self, fail_times=0):
        self.calls = []
        self.committed = set()
        self.fail_times = fail_times

    def __call__(self, pointer):
        self.calls.append(dict(pointer))
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("push rejected")
        if pointer["task_id"] in self.committed:
            return "already"
        self.committed.add(pointer["task_id"])
        return "committed"


class PollerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "state.db")
        self.status_path = Path(self.tmp.name) / "status.json"

    def tearDown(self):
        self.tmp.cleanup()

    def make_poller(self, source, committer=None, **kw):
        return ReadbackPoller(
            source, self.db, committer=committer,
            status_path=self.status_path, now_fn=lambda: NOW, **kw)

    def ledger(self):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM readbacks")]
        conn.close()
        return rows

    def status(self):
        return json.loads(self.status_path.read_text())


class TestHappyPath(PollerTestCase):
    def test_happy_path_committer_called_once_and_ledger_committed(self):
        committer = FakeCommitter()
        summary = self.make_poller(FakeSource(), committer).poll_once()
        self.assertEqual(summary.committed, 1)
        self.assertEqual(summary.mismatches, 0)
        self.assertEqual(len(committer.calls), 1)
        self.assertEqual(committer.calls[0]["verdict"], "PASS")
        self.assertEqual(committer.calls[0]["result_ref"],
                         "REVIEWS/T-1-r2-run42.md")
        rows = self.ledger()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outcome"], "committed")
        self.assertEqual(rows[0]["verdict"], "PASS")
        self.assertEqual(rows[0]["attempts"], 1)
        st = self.status()
        self.assertEqual(st["state"], "ok")
        self.assertEqual(st["committed_total"], 1)
        self.assertEqual(st["mismatch_total"], 0)
        self.assertFalse(st["alert_24h"])

    def test_all_verdict_enum_values_accepted(self):
        for verdict in ("PASS", "REVISE", "NEEDS REVISION", "FAIL", "BLOCKED"):
            with self.subTest(verdict=verdict):
                self.db = str(Path(self.tmp.name) / f"{verdict}.db")
                source = FakeSource(results={
                    (REVIEW_SHA, "REVIEWS/T-1-r2-run42.md"):
                        make_result(verdict=verdict)})
                committer = FakeCommitter()
                summary = self.make_poller(source, committer).poll_once()
                self.assertEqual(summary.committed, 1)
                self.assertEqual(self.ledger()[0]["verdict"], verdict)


class TestMismatch(PollerTestCase):
    def assert_mismatch(self, source, detail_fragment):
        committer = FakeCommitter()
        poller = self.make_poller(source, committer)
        summary = poller.poll_once()
        self.assertEqual(summary.committed, 0)
        self.assertEqual(summary.mismatches, 1)
        self.assertEqual(committer.calls, [])  # never marks
        rows = self.ledger()
        self.assertEqual(rows[0]["outcome"], "result_mismatch")
        self.assertIn(detail_fragment, rows[0]["detail"])
        # Terminal: a second poll does not retry and still never commits.
        summary2 = poller.poll_once()
        self.assertEqual(summary2.mismatches, 0)
        self.assertEqual(summary2.skipped_terminal, 1)
        self.assertEqual(committer.calls, [])
        self.assertEqual(self.status()["mismatch_total"], 1)

    def result_source(self, text):
        return FakeSource(results={(REVIEW_SHA, "REVIEWS/T-1-r2-run42.md"): text})

    def test_task_id_mismatch(self):
        self.assert_mismatch(self.result_source(make_result(task_id="T-OTHER")),
                             "task_id_mismatch")

    def test_delivery_sha_mismatch(self):
        self.assert_mismatch(
            self.result_source(make_result(delivery_sha="c" * 40)),
            "delivery_sha_mismatch")

    def test_run_id_mismatch(self):
        self.assert_mismatch(self.result_source(make_result(run_id="run99")),
                             "run_id_mismatch")

    def test_review_round_mismatch(self):
        self.assert_mismatch(self.result_source(make_result(review_round="3")),
                             "review_round_mismatch")

    def test_verdict_illegal(self):
        self.assert_mismatch(self.result_source(make_result(verdict="APPROVED")),
                             "verdict_invalid")

    def test_next_action_missing(self):
        self.assert_mismatch(self.result_source(make_result(next_action=None)),
                             "missing_header_field:next_action")

    def test_not_ancestor(self):
        self.assert_mismatch(FakeSource(ancestors=set()),
                             "review_commit_sha_not_ancestor")

    def test_result_missing_at_sha(self):
        self.assert_mismatch(FakeSource(results={}), "result_missing")

    def test_review_commit_sha_not_40hex(self):
        source = FakeSource(pointers=[make_pointer(review_commit_sha="abc123")])
        self.assert_mismatch(source, "review_commit_sha_invalid")

    def test_result_ref_wrong_shape(self):
        source = FakeSource(pointers=[make_pointer(result_ref="REVIEWS/other.md")])
        self.assert_mismatch(source, "result_ref_mismatch")


class TestSkipsAndRestart(PollerTestCase):
    def test_already_committed_pointer_skipped(self):
        source = FakeSource(pointers=[make_pointer(status="committed")])
        committer = FakeCommitter()
        summary = self.make_poller(source, committer).poll_once()
        self.assertEqual(summary.skipped_committed, 1)
        self.assertEqual(summary.examined, 0)
        self.assertEqual(committer.calls, [])
        self.assertEqual(source.fetch_calls, 0)

    def test_restart_same_db_does_not_recommit(self):
        committer = FakeCommitter()
        self.make_poller(FakeSource(), committer).poll_once()
        self.assertEqual(len(committer.calls), 1)
        # Simulate restart: brand-new poller, same db; pointer file still
        # shows replied (not yet observed as committed).
        summary = self.make_poller(FakeSource(), committer).poll_once()
        self.assertEqual(summary.committed, 0)
        self.assertEqual(summary.skipped_terminal, 1)
        self.assertEqual(len(committer.calls), 1)
        self.assertEqual(len(self.ledger()), 1)


class TestNetworkAndCommitterRetry(PollerTestCase):
    def test_network_failure_then_recovery_commits_once(self):
        source = FakeSource()
        source.fetch_failures = 1
        committer = FakeCommitter()
        poller = self.make_poller(source, committer)
        s1 = poller.poll_once()
        self.assertTrue(s1.offline)
        self.assertEqual(s1.committed, 0)
        self.assertEqual(committer.calls, [])
        self.assertEqual(self.ledger()[0]["outcome"], "pending_retry")
        self.assertEqual(self.status()["state"], "offline")
        s2 = poller.poll_once()
        self.assertEqual(s2.committed, 1)
        self.assertEqual(len(committer.calls), 1)
        rows = self.ledger()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outcome"], "committed")

    def test_list_pointers_network_failure_is_offline_not_terminal(self):
        source = FakeSource()
        source.list_failures = 1
        committer = FakeCommitter()
        poller = self.make_poller(source, committer)
        s1 = poller.poll_once()
        self.assertTrue(s1.offline)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.status()["state"], "offline")
        s2 = poller.poll_once()
        self.assertEqual(s2.committed, 1)
        self.assertEqual(len(committer.calls), 1)

    def test_ancestor_network_failure_retries(self):
        source = FakeSource()
        source.ancestor_failures = 1
        committer = FakeCommitter()
        poller = self.make_poller(source, committer)
        self.assertTrue(poller.poll_once().offline)
        self.assertEqual(poller.poll_once().committed, 1)
        self.assertEqual(len(committer.calls), 1)

    def test_committer_fails_then_succeeds_one_terminal_outcome(self):
        committer = FakeCommitter(fail_times=1)
        poller = self.make_poller(FakeSource(), committer)
        s1 = poller.poll_once()
        self.assertEqual(s1.commit_errors, 1)
        self.assertEqual(s1.committed, 0)
        row = self.ledger()[0]
        self.assertEqual(row["outcome"], "commit_error")  # not terminal
        self.assertEqual(row["attempts"], 1)
        s2 = poller.poll_once()
        self.assertEqual(s2.committed, 1)
        rows = self.ledger()
        self.assertEqual(len(rows), 1)  # exactly one terminal row
        self.assertEqual(rows[0]["outcome"], "committed")
        self.assertEqual(rows[0]["attempts"], 2)
        self.assertEqual(len(committer.calls), 2)
        # And no further calls after terminal.
        poller.poll_once()
        self.assertEqual(len(committer.calls), 2)

    def test_crash_after_commit_idempotent_already(self):
        # Committer already committed externally (crash before ledger write);
        # its idempotent contract returns "already", ledger lands committed.
        committer = FakeCommitter()
        committer.committed.add("T-1")
        summary = self.make_poller(FakeSource(), committer).poll_once()
        self.assertEqual(summary.committed, 1)
        self.assertEqual(summary.already_committed, 1)
        self.assertEqual(self.ledger()[0]["outcome"], "committed")
        self.assertEqual(self.ledger()[0]["detail"], "already_committed")


class TestDryRunAndAlert(PollerTestCase):
    def test_dry_run_validates_without_marking_then_real_run_commits(self):
        poller = self.make_poller(FakeSource(), committer=None)
        s1 = poller.poll_once()
        self.assertEqual(s1.dry_run_validated, 1)
        self.assertEqual(s1.committed, 0)
        self.assertEqual(self.ledger()[0]["outcome"], "validated_dry_run")
        self.assertTrue(self.status()["dry_run"])
        # Dry-run again: no duplicate work.
        self.assertEqual(poller.poll_once().skipped_terminal, 1)
        # Later run with a committer upgrades the same row to committed.
        committer = FakeCommitter()
        s3 = self.make_poller(FakeSource(), committer).poll_once()
        self.assertEqual(s3.committed, 1)
        self.assertEqual(len(committer.calls), 1)
        rows = self.ledger()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outcome"], "committed")

    def test_over_24h_alert_flag_without_state_change(self):
        pointer = make_pointer(updated_at=iso(NOW - 25 * 3600))
        # Mismatch keeps it replied/uncommitted; alert must still fire and
        # the pointer status itself is untouched.
        source = FakeSource(
            pointers=[pointer],
            results={(REVIEW_SHA, "REVIEWS/T-1-r2-run42.md"):
                     make_result(verdict="NOPE")})
        summary = self.make_poller(source, FakeCommitter()).poll_once()
        st = self.status()
        self.assertTrue(st["replied_over_24h"])
        self.assertTrue(st["alert_24h"])
        self.assertAlmostEqual(st["oldest_replied_age_s"], 25 * 3600, places=3)
        self.assertEqual(pointer["status"], "replied")
        self.assertEqual(summary.mismatches, 1)

    def test_under_24h_no_alert_and_committed_excluded_from_age(self):
        old_committed = make_pointer(
            task_id="T-OLD", run_id="run1",
            result_ref="REVIEWS/T-OLD-r2-run1.md",
            updated_at=iso(NOW - 100 * 3600))
        source = FakeSource(pointers=[make_pointer(), old_committed])
        # T-OLD has no result file -> mismatch, still uncommitted & old.
        # Remove it: use only the fresh pointer for the no-alert check.
        source.pointers = [make_pointer(updated_at=iso(NOW - 23 * 3600))]
        self.make_poller(source, FakeCommitter()).poll_once()
        st = self.status()
        self.assertFalse(st["alert_24h"])
        # Fresh pointer is now ledger-committed, so age no longer counts it.
        self.assertIsNone(st["oldest_replied_age_s"])



class TestSubmissionProofGate(PollerTestCase):
    """F3 (zero-cost E2E Rev2): a replied pointer may reach the committer
    only after full authoritative v1.1 validation plus the explicit
    submitted/ui_confirmed evidence binding.  Missing, malformed,
    wrong-run, wrong-kind or bad-time proof must never invoke the
    committer and never land committed -- even though the result file
    and header otherwise match perfectly (FakeSource defaults)."""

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
            "submission_extra_key": make_pointer(
                submission={**sub(), "extra": 1}),
            "evidence_missing": make_pointer(
                submission={"phase": "submitted", "attempt_id": "run42"}),
            "evidence_not_object": make_pointer(
                submission=sub(evidence="ui_confirmed")),
            "phase_started": make_pointer(submission=sub(
                phase="started",
                evidence={"kind": "submit_started",
                          "at": "2026-12-01T00:01:00Z",
                          "detail": "about to send"})),
            "phase_not_started": make_pointer(submission=sub(
                phase="not_started",
                evidence={"kind": "claim_checkpoint",
                          "at": "2026-12-01T00:01:00Z",
                          "detail": "claimed"})),
            "attempt_id_wrong_run": make_pointer(
                submission=sub(attempt_id="run99")),
            "attempt_id_missing_run": make_pointer(
                submission=sub(attempt_id=None)),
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
            "attempt_bool": make_pointer(attempt=True),
            "schema_version_old": make_pointer(schema_version="1.0"),
            "unknown_field": make_pointer(surprise="field"),
            "delivery_sha_short": make_pointer(delivery_sha="abc123"),
            "artifact_ref_not_allowlisted": make_pointer(
                artifact_refs=["/etc/passwd"]),
            "last_error_malformed": make_pointer(last_error={"code": "X"}),
        }

    def test_invalid_submission_proof_never_commits(self):
        for name, pointer in self.mutations().items():
            with self.subTest(case=name):
                self.db = str(Path(self.tmp.name) / f"{name}.db")
                # Header/result still match the pointer identity fields
                # the old gate checked; only the proof/contract is bad.
                # (delivery_sha_short also breaks the header match, but
                # the pointer gate must fire first: detail proves it.)
                source = FakeSource(pointers=[pointer])
                committer = FakeCommitter()
                poller = self.make_poller(source, committer)
                summary = poller.poll_once()
                self.assertEqual(summary.committed, 0)
                self.assertEqual(summary.mismatches, 1)
                self.assertEqual(committer.calls, [])
                rows = self.ledger()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["outcome"], "result_mismatch")
                self.assertIn("pointer_invalid", rows[0]["detail"])
                # Terminal: re-polling never retries into a commit.
                summary2 = poller.poll_once()
                self.assertEqual(summary2.committed, 0)
                self.assertEqual(summary2.skipped_terminal, 1)
                self.assertEqual(committer.calls, [])

    def test_validator_load_failure_fails_closed_then_recovers(self):
        committer = FakeCommitter()
        with mock.patch.object(
                readback_auto, "_load_authoritative_validator",
                side_effect=RuntimeError("validator gone"), create=True):
            summary = self.make_poller(FakeSource(), committer).poll_once()
        self.assertEqual(summary.committed, 0)
        self.assertEqual(committer.calls, [])
        rows = self.ledger()
        self.assertEqual(rows[0]["outcome"], "pending_retry")
        self.assertIn("validator_unavailable", rows[0]["detail"])
        # Not terminal: once the validator is back, the same pointer
        # validates and commits exactly once.
        summary2 = self.make_poller(FakeSource(), committer).poll_once()
        self.assertEqual(summary2.committed, 1)
        self.assertEqual(len(committer.calls), 1)
        self.assertEqual(self.ledger()[0]["outcome"], "committed")

    def test_validator_raising_during_validation_fails_closed(self):
        class ExplodingValidator:
            @staticmethod
            def validate_pointer(*args, **kwargs):
                raise RuntimeError("boom")

        committer = FakeCommitter()
        with mock.patch.object(
                readback_auto, "_load_authoritative_validator",
                return_value=ExplodingValidator, create=True):
            summary = self.make_poller(FakeSource(), committer).poll_once()
        self.assertEqual(summary.committed, 0)
        self.assertEqual(committer.calls, [])
        self.assertEqual(self.ledger()[0]["outcome"], "pending_retry")
        self.assertIn("validator_unavailable", self.ledger()[0]["detail"])

class FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestGitHubSourceNoNetwork(unittest.TestCase):
    """GitHub source request shaping / error mapping via a fake opener."""

    def make_source(self, handler):
        self.requests = []

        def opener(req, timeout=None):
            self.requests.append(req.full_url)
            return handler(req.full_url)

        return GitHubReadbackSource("octo", "repo", opener=opener)

    def test_fetch_result_uses_ref_and_decodes_base64(self):
        text = make_result()

        def handler(url):
            return FakeResponse({
                "type": "file", "encoding": "base64",
                "content": base64.b64encode(text.encode()).decode(),
            })

        source = self.make_source(handler)
        got = source.fetch_result(REVIEW_SHA, "REVIEWS/T-1-r2-run42.md")
        self.assertEqual(got, text)
        self.assertIn("/contents/REVIEWS/T-1-r2-run42.md", self.requests[0])
        self.assertIn(f"ref={REVIEW_SHA}", self.requests[0])

    def test_fetch_result_404_is_result_missing(self):
        def handler(url):
            raise urllib.error.HTTPError(url, 404, "nf", None, io.BytesIO())

        source = self.make_source(handler)
        with self.assertRaises(ResultMissing):
            source.fetch_result(REVIEW_SHA, "REVIEWS/T-1-r2-run42.md")

    def test_fetch_result_500_is_network_unavailable(self):
        def handler(url):
            raise urllib.error.HTTPError(url, 500, "err", None, io.BytesIO())

        source = self.make_source(handler)
        with self.assertRaises(NetworkUnavailable):
            source.fetch_result(REVIEW_SHA, "REVIEWS/T-1-r2-run42.md")

    def test_is_ancestor_compare_statuses(self):
        for status, expected in (("ahead", True), ("identical", True),
                                 ("behind", False), ("diverged", False)):
            with self.subTest(status=status):
                source = self.make_source(
                    lambda url, s=status: FakeResponse({"status": s}))
                self.assertIs(source.is_ancestor(REVIEW_SHA), expected)
                self.assertIn(f"/compare/{REVIEW_SHA}...master",
                              self.requests[0])

    def test_is_ancestor_unknown_sha_404_is_false(self):
        def handler(url):
            raise urllib.error.HTTPError(url, 404, "nf", None, io.BytesIO())

        source = self.make_source(handler)
        self.assertFalse(source.is_ancestor(REVIEW_SHA))

    @staticmethod
    def contents_file(payload_text):
        return {"type": "file", "encoding": "base64",
                "content": base64.b64encode(
                    payload_text.encode()).decode()}

    def inbox_handler(self, files, listing_status=None):
        """files: {name: payload_text}; serves dir listing + file bodies."""
        def handler(url):
            if url.endswith("/contents/chatgpt-inbox?ref=master"):
                if listing_status:
                    raise urllib.error.HTTPError(
                        url, listing_status, "err", None, io.BytesIO())
                return FakeResponse(
                    [{"name": name, "path": f"chatgpt-inbox/{name}",
                      "type": "file"} for name in files]
                    + [{"name": "subdir", "path": "chatgpt-inbox/subdir",
                        "type": "dir"}])
            for name, text in files.items():
                if f"/contents/chatgpt-inbox/{name}?ref=master" in url:
                    return FakeResponse(self.contents_file(text))
            raise urllib.error.HTTPError(url, 404, "nf", None, io.BytesIO())
        return handler

    def test_list_pointers_enumerates_inbox_json_files(self):
        p1 = make_pointer()
        p2 = make_pointer(task_id="T-2", run_id="run7",
                          result_ref="REVIEWS/T-2-r2-run7.md",
                          status="pending")
        source = self.make_source(self.inbox_handler({
            "T-2.json": json.dumps(p2),
            "T-1.json": json.dumps(p1),
            "README.md": "not a pointer",
        }))
        pointers = source.list_pointers()
        # Sorted by filename; README.md and the subdir entry ignored.
        self.assertEqual(pointers, [p1, p2])
        self.assertIn("/contents/chatgpt-inbox?ref=master", self.requests[0])
        self.assertEqual(len(self.requests), 3)  # listing + 2 json files

    def test_list_pointers_skips_bad_files(self):
        good = make_pointer()
        source = self.make_source(self.inbox_handler({
            "T-1.json": json.dumps(good),
            "bad-json.json": "{not json",
            "non-dict.json": json.dumps(["a", "list"]),
            "scalar.json": "42",
        }))
        self.assertEqual(source.list_pointers(), [good])

    def test_list_pointers_skips_undecodable_content(self):
        good = make_pointer()

        def handler(url):
            if url.endswith("/contents/chatgpt-inbox?ref=master"):
                return FakeResponse([
                    {"name": "T-1.json", "path": "chatgpt-inbox/T-1.json",
                     "type": "file"},
                    {"name": "broken.json",
                     "path": "chatgpt-inbox/broken.json", "type": "file"},
                ])
            if "broken.json" in url:
                return FakeResponse({"type": "file", "encoding": "base64",
                                     "content": "!!!not-base64!!!"})
            return FakeResponse(self.contents_file(json.dumps(good)))

        source = self.make_source(handler)
        self.assertEqual(source.list_pointers(), [good])

    def test_list_pointers_missing_inbox_dir_is_empty(self):
        def handler(url):
            raise urllib.error.HTTPError(url, 404, "nf", None, io.BytesIO())

        source = self.make_source(handler)
        self.assertEqual(source.list_pointers(), [])
        self.assertIn("/contents/chatgpt-inbox?ref=master", self.requests[0])

    def test_list_pointers_listing_500_is_offline(self):
        source = self.make_source(
            self.inbox_handler({}, listing_status=500))
        with self.assertRaises(NetworkUnavailable):
            source.list_pointers()
        # Poller maps that to offline / pending_retry, never terminal.
        with tempfile.TemporaryDirectory() as tmp:
            poller = ReadbackPoller(
                source, str(Path(tmp) / "s.db"),
                committer=FakeCommitter(),
                status_path=Path(tmp) / "status.json",
                now_fn=lambda: NOW)
            summary = poller.poll_once()
            self.assertTrue(summary.offline)
            self.assertEqual(summary.mismatches, 0)
            st = json.loads((Path(tmp) / "status.json").read_text())
            self.assertEqual(st["state"], "offline")

    def test_legacy_pointers_path_kwarg_rejected(self):
        with self.assertRaises(TypeError):
            GitHubReadbackSource("octo", "repo",
                                 pointers_path="pointers.json")


def run_git(cwd, *args):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    proc = subprocess.run(["git", "-C", str(cwd), *args],
                          capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout.strip()


class TestGitReadbackSource(unittest.TestCase):
    """Real temp origin + clone; no network (file paths only).

    Commit 1 (result file) is cloned; commit 2 (pointer + bad files)
    lands in origin afterwards, so list_pointers must fetch to see it.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.origin = root / "origin"
        self.clone = root / "clone"
        (self.origin / "REVIEWS").mkdir(parents=True)
        (self.origin / "REVIEWS" / "T-1-r2-run42.md").write_text(
            make_result())
        subprocess.run(
            ["git", "init", "-q", "-b", "master", str(self.origin)],
            check=True, capture_output=True)
        for key, value in (("user.email", "t@example.com"),
                           ("user.name", "t"),
                           ("commit.gpgsign", "false")):
            run_git(self.origin, "config", key, value)
        run_git(self.origin, "add", "-A")
        run_git(self.origin, "commit", "-qm", "result")
        self.result_sha = run_git(self.origin, "rev-parse", "HEAD")
        subprocess.run(
            ["git", "clone", "-q", str(self.origin), str(self.clone)],
            check=True, capture_output=True)
        for key, value in (("user.email", "t@example.com"),
                           ("user.name", "t"),
                           ("commit.gpgsign", "false")):
            run_git(self.clone, "config", key, value)
        self.clone_head = run_git(self.clone, "rev-parse", "HEAD")
        # Commit 2 in origin only: pointer + files that must be skipped.
        inbox = self.origin / "chatgpt-inbox"
        (inbox / "sub").mkdir(parents=True)
        (inbox / "T-1.json").write_text(json.dumps(make_pointer(
            review_commit_sha=self.result_sha)))
        (inbox / "bad.json").write_text("{not json")
        (inbox / "list.json").write_text("[1, 2]")
        (inbox / "README.md").write_text("not a pointer")
        (inbox / "sub" / "nested.json").write_text(
            json.dumps(make_pointer(task_id="nested")))
        run_git(self.origin, "add", "-A")
        run_git(self.origin, "commit", "-qm", "pointer")
        self.head_sha = run_git(self.origin, "rev-parse", "HEAD")
        self.source = GitReadbackSource(self.clone)

    def tearDown(self):
        self._tmp.cleanup()

    def test_list_pointers_fetches_and_skips_bad_files(self):
        pointers = self.source.list_pointers()
        self.assertEqual([p["task_id"] for p in pointers], ["T-1"])
        self.assertEqual(pointers[0]["review_commit_sha"],
                         self.result_sha)
        # Fetch only: working tree and local branch untouched.
        self.assertFalse(
            (self.clone / "chatgpt-inbox" / "T-1.json").exists())
        self.assertEqual(run_git(self.clone, "rev-parse", "HEAD"),
                         self.clone_head)
        self.assertEqual(run_git(self.clone, "status", "--porcelain"),
                         "")

    def test_fetch_result_and_missing(self):
        self.source.list_pointers()  # fetch first, as the poller does
        text = self.source.fetch_result(
            self.result_sha, "REVIEWS/T-1-r2-run42.md")
        self.assertEqual(text, make_result())
        with self.assertRaises(ResultMissing):
            self.source.fetch_result(
                self.result_sha, "REVIEWS/nope.md")
        with self.assertRaises(ResultMissing):
            self.source.fetch_result("f" * 40, "REVIEWS/T-1-r2-run42.md")
        with self.assertRaises(ResultMissing):
            self.source.fetch_result(self.result_sha, "REVIEWS")

    def test_is_ancestor_true_false_unknown(self):
        self.source.list_pointers()
        self.assertTrue(self.source.is_ancestor(self.result_sha))
        self.assertTrue(self.source.is_ancestor(self.head_sha))
        self.assertFalse(self.source.is_ancestor("f" * 40))
        # Existing object that is not on origin/master: a dangling
        # commit whose parent is the result commit.
        tree = run_git(self.clone, "rev-parse",
                       f"{self.result_sha}^{{tree}}")
        dangling = run_git(
            self.clone, "commit-tree", tree, "-p", self.result_sha,
            "-m", "dangling")
        self.assertFalse(self.source.is_ancestor(dangling))

    def test_fetch_failure_is_offline(self):
        run_git(self.clone, "remote", "set-url", "origin",
                str(Path(self._tmp.name) / "no-such-repo"))
        with self.assertRaises(NetworkUnavailable):
            self.source.list_pointers()

    def test_invalid_repo_is_network_unavailable_not_terminal(self):
        source = GitReadbackSource(Path(self._tmp.name) / "nope")
        with self.assertRaises(NetworkUnavailable):
            source.list_pointers()
        with self.assertRaises(NetworkUnavailable):
            source.is_ancestor(self.result_sha)
        with self.assertRaises(NetworkUnavailable):
            source.fetch_result(self.result_sha, "REVIEWS/T-1-r2-run42.md")

    def test_cli_git_repo_dir_without_owner_repo(self):
        root = Path(self._tmp.name)
        rc = main([
            "--once", "--git-repo-dir", str(self.clone),
            "--state-db", str(root / "state.db"),
            "--status", str(root / "status.json")])
        self.assertEqual(rc, 0)
        conn = sqlite3.connect(str(root / "state.db"))
        try:
            rows = conn.execute(
                "SELECT outcome FROM readbacks").fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [("validated_dry_run",)])

    def test_cli_requires_a_source(self):
        with self.assertRaises(SystemExit):
            main(["--once", "--state-db", "x.db", "--status", "s.json"])
        with self.assertRaises(SystemExit):
            main(["--once", "--owner", "octo",
                  "--state-db", "x.db", "--status", "s.json"])


class TestCli(PollerTestCase):
    def test_cli_dry_run_without_commit_cmd(self):
        rc = main(
            ["--once", "--owner", "octo", "--repo", "repo",
             "--state-db", self.db, "--status", str(self.status_path)],
            source=FakeSource(),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(self.ledger()[0]["outcome"], "validated_dry_run")

    def test_cli_commit_cmd_placeholders(self):
        marker = Path(self.tmp.name) / "committed.txt"
        template = (
            "python3 -c \"import sys; open(sys.argv[1],'w').write("
            "' '.join(sys.argv[2:]))\" "
            f"{marker} {{task_id}} {{delivery_sha}} {{review_round}} "
            "{run_id} {result_ref} {review_commit_sha}"
        )
        rc = main(
            ["--once", "--owner", "octo", "--repo", "repo",
             "--state-db", self.db, "--status", str(self.status_path),
             "--commit-cmd", template],
            source=FakeSource(),
        )
        self.assertEqual(rc, 0)
        self.assertEqual(
            marker.read_text(),
            f"T-1 {DELIVERY_SHA} 2 run42 REVIEWS/T-1-r2-run42.md {REVIEW_SHA}",
        )
        self.assertEqual(self.ledger()[0]["outcome"], "committed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
