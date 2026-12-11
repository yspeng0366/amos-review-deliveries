#!/usr/bin/env python3
"""Rev2 regression tests: F1 recoverable outbox, F2 full pointer
validation before dispatch, F4 dispatch-outcome classification.

Verdict: REVIEWS/zero-cost-e2e-drill-20261211-r1-...-1.md (F1/F2/F4).
These tests are written against the required behaviour and fail on the
pre-Rev2 watcher (permanent key consumption, selector-only gating,
unclassified dispatch outcomes).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import watcher_auto
from watcher_auto import PointerSource, ResidentWatcher, make_runner_dispatch

SHA_A = "a" * 40
HEAD = "c" * 40


def make_pointer(**extra):
    pointer = {
        "schema_version": "1.1",
        "task_id": "task-1",
        "delivery_sha": SHA_A,
        "review_round": 1,
        "artifact_refs": ["REVIEWS/DELIVERY.md"],
        "requested_at": "2026-12-11T10:00:00Z",
        "updated_at": "2026-12-11T10:00:00Z",
        "status": "pending",
        "run_id": None,
        "result_ref": None,
        "review_commit_sha": None,
        "attempt": 0,
        "submission": None,
        "last_error": None,
    }
    pointer.update(extra)
    return pointer


def claimed_pointer():
    return make_pointer(
        status="claimed", attempt=1, run_id="run-task-1-r1-1",
        submission={"phase": "not_started",
                    "attempt_id": "run-task-1-r1-1",
                    "evidence": {"kind": "claim_checkpoint",
                                 "at": "2026-12-11T10:05:00Z",
                                 "detail": "claim checkpoint"}})


class FakeSource(PointerSource):
    def __init__(self, pointers=None):
        self.pointers = list(pointers or [])

    def head_sha(self):
        return HEAD

    def list_pointers(self):
        out = []
        for item in self.pointers:
            if len(item) == 3:
                path, pointer, raw = item
                out.append((path, json.loads(json.dumps(pointer)), raw))
            else:
                path, pointer = item
                out.append((path, json.loads(json.dumps(pointer))))
        return out


class Rev2Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db = root / "state.db"
        self.status_path = root / "status.json"
        self.calls = []

    def tearDown(self):
        self._tmp.cleanup()

    def source(self, pointer=None):
        return FakeSource([("chatgpt-inbox/task-1.json",
                            pointer if pointer is not None
                            else make_pointer())])

    def watcher(self, source, dispatch, **kwargs):
        return ResidentWatcher(source, self.db, self.status_path,
                               dispatch=dispatch, **kwargs)

    def rows(self):
        conn = sqlite3.connect(str(self.db))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM discovered ORDER BY task_id, review_round")]
        finally:
            conn.close()

    def status(self):
        return json.loads(self.status_path.read_text(encoding="utf-8"))

    def done_dispatch(self, pointer):
        self.calls.append(pointer)
        return {"status": "ok", "returncode": 0, "result": "done"}


class TestF1RecoverableOutbox(Rev2Case):
    def test_crash_after_discovery_commit_recovers_same_run_id(self):
        # Process death (SystemExit) after the ledger commit, during
        # dispatch: the key must not be permanently consumed.
        def dying(pointer):
            self.calls.append(pointer)
            raise SystemExit(137)

        src = self.source()
        with self.watcher(src, dying, dispatch_idempotent=True) as w:
            with self.assertRaises(SystemExit):
                w.poll_once()
        self.assertEqual(self.rows()[0]["state"], "dispatching")

        with self.watcher(src, self.done_dispatch,
                          dispatch_idempotent=True) as w2:
            summary = w2.poll_once()
        self.assertEqual(len(self.calls), 2)
        # Same immutable run identity on re-dispatch.
        self.assertEqual(self.calls[0]["run_id"], self.calls[1]["run_id"])
        self.assertEqual(summary["dispatched"][0]["classification"], "done")
        self.assertEqual(self.rows()[0]["state"], "done")
        # And a further poll does not resend.
        with self.watcher(src, self.done_dispatch,
                          dispatch_idempotent=True) as w3:
            w3.poll_once()
        self.assertEqual(len(self.calls), 2)

    def test_queued_row_recovers_after_restart(self):
        # Crash between queueing (discovery commit) and dispatch start.
        src = self.source()
        with self.watcher(src, self.done_dispatch,
                          dispatch_idempotent=True):
            pass  # create/migrate schema only
        conn = sqlite3.connect(str(self.db))
        cols = {r[1] for r in conn.execute("PRAGMA table_info(discovered)")}
        self.assertIn("state", cols, "outbox state column missing")
        conn.execute(
            "INSERT INTO discovered (task_id, delivery_sha, review_round,"
            " first_seen_at, head_sha, action, run_id, outcome, state,"
            " attempts, pointer_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("task-1", SHA_A, 1, "2026-12-11T10:00:00Z", HEAD,
             "dispatched", "run-task-1-r1-1", "queued", "queued", 0,
             json.dumps(make_pointer())))
        conn.commit()
        conn.close()
        with self.watcher(src, self.done_dispatch,
                          dispatch_idempotent=True) as w:
            w.poll_once()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["run_id"], "run-task-1-r1-1")
        self.assertEqual(self.rows()[0]["state"], "done")

    def test_spawn_failure_is_retryable_then_recovers(self):
        results = [{"status": "spawn_failed", "returncode": None,
                    "result": "spawn_failed"},
                   {"status": "ok", "returncode": 0, "result": "done"}]

        def dispatch(pointer):
            self.calls.append(pointer)
            return results.pop(0)

        src = self.source()
        with self.watcher(src, dispatch) as w:
            summary = w.poll_once()
            self.assertEqual(summary["dispatched"][0]["classification"],
                             "spawn_failed")
            self.assertTrue(summary["dispatched"][0]["retryable"])
            self.assertEqual(self.rows()[0]["state"], "retryable")
            self.assertTrue(self.status()["degraded"])
            w.poll_once()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0]["run_id"], self.calls[1]["run_id"])
        self.assertEqual(self.rows()[0]["state"], "done")
        self.assertFalse(self.status()["degraded"])

    def test_dispatch_exception_idempotent_recovers(self):
        attempts = []

        def flaky(pointer):
            attempts.append(pointer)
            if len(attempts) == 1:
                raise RuntimeError("runner exploded")
            return {"status": "ok", "returncode": 0, "result": "done"}

        src = self.source()
        with self.watcher(src, flaky, dispatch_idempotent=True) as w:
            w.poll_once()
            self.assertEqual(self.rows()[0]["state"], "retryable")
            w.poll_once()
        self.assertEqual(len(attempts), 2)
        self.assertEqual(self.rows()[0]["state"], "done")

    def test_dispatch_exception_non_idempotent_needs_manual(self):
        def boom(pointer):
            self.calls.append(pointer)
            raise RuntimeError("unknown whether UI started")

        src = self.source()
        with self.watcher(src, boom) as w:  # not idempotent: no resend
            w.poll_once()
            w.poll_once()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.rows()[0]["state"], "needs_manual")
        status = self.status()
        self.assertTrue(status["degraded"])
        self.assertEqual(status["failures"][0]["recovery_owner"],
                         "operator")

    def test_timeout_runner_unclaimed_recovers(self):
        # Runner never claimed (timeout before claim): re-dispatch of the
        # same key executes exactly once.
        runner_ledger = {}
        ui_sends = []

        def dispatch(pointer):
            self.calls.append(pointer)
            key = (pointer["task_id"], pointer["delivery_sha"],
                   pointer["review_round"])
            if len(self.calls) == 1:
                return {"status": "timeout", "returncode": None}
            if key in runner_ledger:
                return {"status": "ok", "returncode": 0,
                        "result": "skipped_no_claim"}
            runner_ledger[key] = pointer["run_id"]
            ui_sends.append(pointer)
            return {"status": "ok", "returncode": 0, "result": "done"}

        src = self.source()
        with self.watcher(src, dispatch, dispatch_idempotent=True) as w:
            w.poll_once()
            self.assertEqual(self.rows()[0]["state"], "retryable")
            w.poll_once()
        self.assertEqual(len(ui_sends), 1)
        self.assertEqual(self.rows()[0]["state"], "done")

    def test_timeout_runner_claimed_safe_duplicate_no_second_ui(self):
        # Runner claimed and UI submission may have started before the
        # timeout: re-dispatch must be refused by the runner ledger
        # (safe duplicate), never a second UI submission.
        runner_ledger = {}
        ui_sends = []

        def dispatch(pointer):
            self.calls.append(pointer)
            key = (pointer["task_id"], pointer["delivery_sha"],
                   pointer["review_round"])
            if key in runner_ledger:
                return {"status": "ok", "returncode": 0,
                        "result": "skipped_no_claim"}
            runner_ledger[key] = pointer["run_id"]
            ui_sends.append(pointer)
            return {"status": "timeout", "returncode": None}

        src = self.source()
        with self.watcher(src, dispatch, dispatch_idempotent=True) as w:
            w.poll_once()
            summary = w.poll_once()
            w.poll_once()
        self.assertEqual(len(ui_sends), 1)
        self.assertEqual(summary["dispatched"][0]["classification"],
                         "safe_duplicate")
        self.assertEqual(self.rows()[0]["state"], "runner_claimed")

    def test_legacy_dispatching_row_migrates_and_recovers(self):
        # Pre-Rev2 DB: row committed as dispatched/dispatching, watcher
        # died before dispatch. Migration must make it recoverable.
        conn = sqlite3.connect(str(self.db))
        conn.execute(
            "CREATE TABLE discovered (task_id TEXT NOT NULL,"
            " delivery_sha TEXT NOT NULL, review_round INTEGER NOT NULL,"
            " first_seen_at TEXT NOT NULL, head_sha TEXT,"
            " action TEXT NOT NULL, run_id TEXT, outcome TEXT,"
            " PRIMARY KEY (task_id, delivery_sha, review_round))")
        conn.execute(
            "INSERT INTO discovered VALUES (?,?,?,?,?,?,?,?)",
            ("task-1", SHA_A, 1, "2026-12-11T10:00:00Z", HEAD,
             "dispatched", "run-task-1-r1-1", "dispatching"))
        conn.commit()
        conn.close()
        src = self.source()
        with self.watcher(src, self.done_dispatch,
                          dispatch_idempotent=True) as w:
            w.poll_once()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["run_id"], "run-task-1-r1-1")
        self.assertEqual(self.rows()[0]["state"], "done")

    def test_recovery_pointer_no_longer_pending_no_dispatch(self):
        def dying(pointer):
            raise SystemExit(137)

        src = self.source()
        with self.watcher(src, dying, dispatch_idempotent=True) as w:
            with self.assertRaises(SystemExit):
                w.poll_once()
        # Meanwhile the pointer was claimed through another path.
        src.pointers = [("chatgpt-inbox/task-1.json", claimed_pointer())]
        with self.watcher(src, self.done_dispatch,
                          dispatch_idempotent=True) as w2:
            w2.poll_once()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.rows()[0]["state"], "runner_claimed")

    def test_recovery_pointer_invalid_now_no_dispatch(self):
        def dying(pointer):
            raise SystemExit(137)

        src = self.source()
        with self.watcher(src, dying, dispatch_idempotent=True) as w:
            with self.assertRaises(SystemExit):
                w.poll_once()
        bad = make_pointer(artifact_refs=["../secret.md"])
        src.pointers = [("chatgpt-inbox/task-1.json", bad)]
        with self.watcher(src, self.done_dispatch,
                          dispatch_idempotent=True) as w2:
            w2.poll_once()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.rows()[0]["state"], "needs_manual")
        self.assertTrue(self.status()["degraded"])


class TestF2FullValidation(Rev2Case):
    def assert_never_dispatched(self, pointer, raw=None):
        item = ("chatgpt-inbox/task-1.json", pointer) if raw is None \
            else ("chatgpt-inbox/task-1.json", pointer, raw)
        src = FakeSource([item])
        with self.watcher(src, self.done_dispatch) as w:
            summary = w.poll_once()
            w.poll_once()
        self.assertEqual(self.calls, [])
        self.assertEqual(summary["dispatched"], [])
        reasons = [s.get("reason", "") for s in summary["skipped"]]
        self.assertTrue(any("invalid" in r for r in reasons), reasons)
        # Invalid pointers are not consumed: no dispatched ledger row.
        self.assertEqual(
            [r for r in self.rows() if r["action"] == "dispatched"], [])

    def test_valid_pointer_executes_control(self):
        with self.watcher(self.source(), self.done_dispatch) as w:
            w.poll_once()
        self.assertEqual(len(self.calls), 1)

    def test_short_delivery_sha(self):
        self.assert_never_dispatched(make_pointer(delivery_sha="abc123"))

    def test_nonhex_delivery_sha(self):
        self.assert_never_dispatched(make_pointer(delivery_sha="g" * 40))

    def test_missing_field(self):
        pointer = make_pointer()
        del pointer["artifact_refs"]
        self.assert_never_dispatched(pointer)

    def test_extra_field(self):
        self.assert_never_dispatched(make_pointer(extra_field="x"))

    def test_invalid_artifact_ref(self):
        self.assert_never_dispatched(
            make_pointer(artifact_refs=["../secret.md"]))
        self.assert_never_dispatched(
            make_pointer(artifact_refs=["etc/passwd.txt"]))

    def test_bad_timestamp(self):
        self.assert_never_dispatched(
            make_pointer(requested_at="2026-12-11 10:00:00"))

    def test_credential_shaped_field(self):
        self.assert_never_dispatched(make_pointer(token="abc"))

    def test_credential_shaped_value(self):
        self.assert_never_dispatched(make_pointer(
            artifact_refs=["REVIEWS/sk-abcdefghijklmnopqrst.md"]))

    def test_oversize_raw_pointer(self):
        pointer = make_pointer()
        raw = json.dumps(pointer).encode() + b" " * (17 * 1024)
        self.assert_never_dispatched(pointer, raw=raw)

    def test_fixed_pointer_same_key_executes_after_invalid(self):
        src = FakeSource([("chatgpt-inbox/task-1.json",
                           make_pointer(extra_field="x"))])
        with self.watcher(src, self.done_dispatch) as w:
            w.poll_once()
            self.assertEqual(self.calls, [])
            src.pointers = [("chatgpt-inbox/task-1.json", make_pointer())]
            w.poll_once()
        self.assertEqual(len(self.calls), 1)

    def test_validator_unavailable_never_executes_then_recovers(self):
        src = self.source()
        with mock.patch.object(watcher_auto,
                               "_validate_pointer_candidates",
                               lambda: []):
            with self.watcher(src, self.done_dispatch) as w:
                summary = w.poll_once()
                self.assertEqual(self.calls, [])
                self.assertTrue(self.status()["degraded"])
                self.assertEqual(self.rows(), [])
        # Validator back: the same pointer now executes (not consumed).
        with self.watcher(src, self.done_dispatch) as w:
            w.poll_once()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(summary["dispatched"], [])

    def test_validator_import_failure_never_executes(self):
        broken = Path(self._tmp.name) / "validate_pointer.py"
        broken.write_text("raise RuntimeError('broken validator')\n")
        src = self.source()
        with mock.patch.object(watcher_auto,
                               "_validate_pointer_candidates",
                               lambda: [broken]):
            with self.watcher(src, self.done_dispatch) as w:
                w.poll_once()
        self.assertEqual(self.calls, [])
        self.assertTrue(self.status()["degraded"])


class TestF4OutcomeClassification(Rev2Case):
    def fake_runner(self, result, returncode):
        path = Path(self._tmp.name) / "fake_runner.py"
        path.write_text(
            "import json, sys\n"
            f"print(json.dumps({{'result': {result!r}}}))\n"
            f"sys.exit({returncode})\n")
        return make_runner_dispatch(str(path), "https://example.invalid/c")

    def pointer(self):
        return make_pointer(run_id="run-task-1-r1-1")

    def test_runner_result_classes(self):
        cases = [
            # (runner result, rc, classification, retryable,
            #  recovery_owner, ui_may_have_started)
            ("done", 0, "done", False, "none", True),
            ("skipped_no_claim", 0, "safe_duplicate", False, "none", False),
            ("lock_held", 3, "lock_held", True, "watcher", False),
            ("failed_pre_send", 1, "pre_claim_failed", True, "watcher",
             False),
            ("milestone_write_failed", 1, "milestone_write_failed", False,
             "operator", True),
            ("submission_unknown", 1, "submission_unknown", False,
             "operator", True),
            ("failed", 1, "runner_failed", False, "operator", True),
        ]
        for result, rc, classification, retryable, owner, ui in cases:
            with self.subTest(result=result):
                out = self.fake_runner(result, rc)(self.pointer())
                self.assertEqual(out["returncode"], rc)
                self.assertEqual(out["classification"], classification)
                self.assertEqual(out["retryable"], retryable)
                self.assertEqual(out["recovery_owner"], owner)
                self.assertEqual(out["ui_may_have_started"], ui)

    def test_runner_spawn_failure_classified_not_raised(self):
        dispatch = make_runner_dispatch(
            "runner_p2.py", "https://example.invalid/c",
            python="/nonexistent/python-xyz")
        out = dispatch(self.pointer())
        self.assertEqual(out["classification"], "spawn_failed")
        self.assertTrue(out["retryable"])
        self.assertEqual(out["recovery_owner"], "watcher")
        self.assertFalse(out["ui_may_have_started"])
        self.assertIsNone(out["returncode"])

    def test_runner_timeout_classified_uncertain(self):
        dispatch = make_runner_dispatch("runner_p2.py", "u")
        expired = subprocess.TimeoutExpired(cmd=["x"], timeout=1,
                                            output=b"", stderr=b"")
        with mock.patch.object(watcher_auto.subprocess, "run",
                               side_effect=expired):
            out = dispatch(self.pointer())
        self.assertEqual(out["classification"], "timeout")
        self.assertTrue(out["ui_may_have_started"])
        # Retryable only via idempotent re-dispatch reconciliation.
        self.assertTrue(out["retryable_if_idempotent"])

    def test_watcher_lock_held_retries_then_done(self):
        results = [{"status": "failed", "returncode": 3,
                    "result": "lock_held"},
                   {"status": "ok", "returncode": 0, "result": "done"}]

        def dispatch(pointer):
            self.calls.append(pointer)
            return results.pop(0)

        with self.watcher(self.source(), dispatch) as w:
            w.poll_once()
            self.assertEqual(self.rows()[0]["state"], "retryable")
            status = self.status()
            self.assertTrue(status["degraded"])
            self.assertEqual(status["failures"][0]["classification"],
                             "lock_held")
            self.assertEqual(status["failures"][0]["recovery_owner"],
                             "watcher")
            w.poll_once()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.rows()[0]["state"], "done")

    def test_watcher_milestone_failure_no_resend_degraded(self):
        def dispatch(pointer):
            self.calls.append(pointer)
            return {"status": "failed", "returncode": 1,
                    "result": "milestone_write_failed"}

        with self.watcher(self.source(), dispatch,
                          dispatch_idempotent=True) as w:
            w.poll_once()
            w.poll_once()
        self.assertEqual(len(self.calls), 1)  # UI may have started
        self.assertEqual(self.rows()[0]["state"], "needs_manual")
        status = self.status()
        self.assertTrue(status["degraded"])
        self.assertEqual(status["failures"][0]["classification"],
                         "milestone_write_failed")
        self.assertEqual(status["failures"][0]["recovery_owner"],
                         "operator")

    def test_watcher_runner_failed_no_resend(self):
        def dispatch(pointer):
            self.calls.append(pointer)
            return {"status": "failed", "returncode": 1, "result": "failed"}

        with self.watcher(self.source(), dispatch,
                          dispatch_idempotent=True) as w:
            w.poll_once()
            w.poll_once()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.rows()[0]["state"], "needs_manual")

    def test_watcher_safe_duplicate_terminal(self):
        def dispatch(pointer):
            self.calls.append(pointer)
            return {"status": "ok", "returncode": 0,
                    "result": "skipped_no_claim"}

        with self.watcher(self.source(), dispatch) as w:
            summary = w.poll_once()
            w.poll_once()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(summary["dispatched"][0]["classification"],
                         "safe_duplicate")
        self.assertEqual(self.rows()[0]["state"], "runner_claimed")
        self.assertFalse(self.status()["degraded"])


if __name__ == "__main__":
    unittest.main()
