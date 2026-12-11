#!/usr/bin/env python3
"""Rev2 regression tests for B-1/B-2/B-3 (zero-cost four-lane review §3).

Crash-window matrix for the UI submission lifecycle:
- crash before click (claimed_not_submitted)      -> lease-expiry takeover OK
- crash after submission_started persisted        -> SUBMISSION_UNKNOWN, no takeover
- crash after submitted persisted                 -> never auto-resend
- response lost (owner reports unknown)           -> SUBMISSION_UNKNOWN, no takeover

These tests are RED on the pre-Rev2 runner_state.py (no phase column, no
mark_* APIs, finish ignores lease_until, failed rows always reclaimable).
Run: python3 -m unittest discover -s watcher/tests -p test_runner_state_rev2.py -v
"""
import sqlite3, subprocess, sys, tempfile, threading, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner_state import TaskLedger

SHA = "a" * 40
T0 = 1000.0


class Rev2Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Path(self.dir.name) / "ledger.sqlite"
        self.led = TaskLedger(self.db)

    def tearDown(self):
        self.dir.cleanup()

    def claim(self, run="run-1", now=T0, lease=100):
        return self.led.claim("t1", SHA, 1, run, lease_seconds=lease, now=now)


class B1CrashWindows(Rev2Base):
    def test_crash_before_click_is_reclaimable(self):
        # Claimed, submission never started, holder dies, lease expires:
        # provably not submitted -> automatic takeover is safe.
        f1 = self.claim()
        self.assertEqual(self.led.status("t1", SHA, 1)["phase"],
                         "claimed_not_submitted")
        f2 = self.claim(run="run-2", now=T0 + 101)
        self.assertEqual((f1, f2), (1, 2))
        st = self.led.status("t1", SHA, 1)
        self.assertEqual((st["phase"], st["attempt"]),
                         ("claimed_not_submitted", 2))

    def test_crash_after_submission_started_is_unknown_no_takeover(self):
        f1 = self.claim()
        self.assertTrue(self.led.mark_submission_started(
            "t1", SHA, 1, f1, now=T0 + 1))
        # Holder dies after the click may have happened; lease expires.
        self.assertIsNone(self.claim(run="run-2", now=T0 + 101))
        st = self.led.status("t1", SHA, 1)
        self.assertEqual(st["phase"], "submission_unknown")
        self.assertEqual(st["state"], "failed")
        self.assertEqual(st["error_code"], "SUBMISSION_UNKNOWN")
        self.assertFalse(st["retryable"])
        # Still blocked arbitrarily later: manual check / new round only.
        self.assertIsNone(self.claim(run="run-3", now=T0 + 10**7))

    def test_crash_after_submitted_never_resends(self):
        f1 = self.claim()
        self.assertTrue(self.led.mark_submission_started(
            "t1", SHA, 1, f1, now=T0 + 1))
        self.assertTrue(self.led.mark_submitted("t1", SHA, 1, f1, now=T0 + 2))
        self.assertIsNone(self.claim(run="run-2", now=T0 + 101))
        self.assertEqual(self.led.status("t1", SHA, 1)["phase"], "submitted")

    def test_crash_after_replied_never_resends(self):
        f1 = self.claim()
        self.led.mark_submission_started("t1", SHA, 1, f1, now=T0 + 1)
        self.led.mark_submitted("t1", SHA, 1, f1, now=T0 + 2)
        self.assertTrue(self.led.mark_replied("t1", SHA, 1, f1, now=T0 + 3))
        self.assertIsNone(self.claim(run="run-2", now=T0 + 101))
        self.assertEqual(self.led.status("t1", SHA, 1)["phase"], "replied")

    def test_response_lost_owner_marks_unknown(self):
        f1 = self.claim()
        self.led.mark_submission_started("t1", SHA, 1, f1, now=T0 + 1)
        self.assertTrue(self.led.mark_submission_unknown(
            "t1", SHA, 1, f1, error="no response within timeout", now=T0 + 50))
        self.assertIsNone(self.claim(run="run-2", now=T0 + 10**7))
        st = self.led.status("t1", SHA, 1)
        self.assertEqual((st["phase"], st["error_code"], st["retryable"]),
                         ("submission_unknown", "SUBMISSION_UNKNOWN", False))

    def test_error_finish_during_submission_coerced_to_unknown(self):
        # A generic retryable error reported while submission outcome is
        # unconfirmed must not become an auto-retry (fail closed).
        f1 = self.claim()
        self.led.mark_submission_started("t1", SHA, 1, f1, now=T0 + 1)
        self.assertTrue(self.led.finish(
            "t1", SHA, 1, f1, error="timed out waiting", error_code="UI_TIMEOUT",
            now=T0 + 50))
        st = self.led.status("t1", SHA, 1)
        self.assertEqual((st["phase"], st["error_code"], st["retryable"]),
                         ("submission_unknown", "SUBMISSION_UNKNOWN", False))
        self.assertIsNone(self.claim(run="run-2", now=T0 + 10**7))

    def test_phase_apis_require_fencing_lease_and_order(self):
        f1 = self.claim()
        # Out of order: submitted/replied before submission_started.
        self.assertFalse(self.led.mark_submitted("t1", SHA, 1, f1, now=T0 + 1))
        self.assertFalse(self.led.mark_replied("t1", SHA, 1, f1, now=T0 + 1))
        # Wrong fencing.
        self.assertFalse(self.led.mark_submission_started(
            "t1", SHA, 1, f1 + 99, now=T0 + 1))
        # Expired lease (nobody took over): stage writes must fail too.
        self.assertFalse(self.led.mark_submission_started(
            "t1", SHA, 1, f1, now=T0 + 100))  # lease_until == T0+100, not > now
        self.assertTrue(self.led.mark_submission_started(
            "t1", SHA, 1, f1, now=T0 + 99))
        # Idempotence is not assumed: second start is rejected.
        self.assertFalse(self.led.mark_submission_started(
            "t1", SHA, 1, f1, now=T0 + 99))

    def test_renew_lease_extends_stage_window(self):
        f1 = self.claim(lease=100)
        self.assertTrue(self.led.renew_lease(
            "t1", SHA, 1, f1, lease_seconds=100, now=T0 + 90))
        self.assertTrue(self.led.mark_submission_started(
            "t1", SHA, 1, f1, now=T0 + 150))
        self.assertFalse(self.led.renew_lease(
            "t1", SHA, 1, f1 + 99, lease_seconds=100, now=T0 + 150))


class B3FinishLease(Rev2Base):
    def test_expired_lease_no_takeover_finish_must_fail(self):
        f1 = self.claim(lease=10)
        # Lease expired, nobody took over: old owner still may not finish.
        self.assertFalse(self.led.finish(
            "t1", SHA, 1, f1, result_ref="late", now=T0 + 11))
        self.assertEqual(self.led.status("t1", SHA, 1)["state"], "claimed")

    def test_finish_at_exact_lease_until_fails_before_succeeds(self):
        f1 = self.claim(lease=10)
        # Rev3 B-4: drive to replied first; lease boundary unchanged.
        self.led.mark_submission_started("t1", SHA, 1, f1, now=T0 + 1)
        self.led.mark_submitted("t1", SHA, 1, f1, now=T0 + 2)
        self.led.mark_replied("t1", SHA, 1, f1, now=T0 + 3)
        self.assertFalse(self.led.finish(
            "t1", SHA, 1, f1, result_ref="edge", now=T0 + 10))
        self.assertTrue(self.led.finish(
            "t1", SHA, 1, f1, result_ref="ok", now=T0 + 9))
        self.assertEqual(self.led.status("t1", SHA, 1)["phase"], "done")


class B2RetryGates(Rev2Base):
    def fail(self, f, now, **kw):
        self.assertTrue(self.led.finish("t1", SHA, 1, f, now=now, **kw))

    def test_nonretryable_error_blocks_claim_forever(self):
        f1 = self.claim()
        self.fail(f1, T0 + 1, error="sha mismatch", error_code="SHA_MISMATCH")
        st = self.led.status("t1", SHA, 1)
        self.assertEqual((st["error_code"], st["retryable"], st["attempt"]),
                         ("SHA_MISMATCH", False, 1))
        self.assertIsNone(st["next_retry_at"])
        self.assertIsNone(self.claim(run="run-2", now=T0 + 10**7))

    def test_retryable_error_backoff_gate(self):
        f1 = self.claim()
        self.fail(f1, T0 + 1, error="ui timeout", error_code="UI_TIMEOUT")
        st = self.led.status("t1", SHA, 1)
        self.assertTrue(st["retryable"])
        self.assertEqual(st["next_retry_at"], T0 + 1 + 30)  # first backoff 30s
        self.assertIsNone(self.claim(run="run-2", now=T0 + 30))  # too early
        f2 = self.claim(run="run-2", now=T0 + 31)
        self.assertEqual(f2, 2)
        # Second failure backs off further (60s).
        self.fail(f2, T0 + 40, error="ui timeout", error_code="UI_TIMEOUT")
        self.assertEqual(self.led.status("t1", SHA, 1)["next_retry_at"],
                         T0 + 40 + 60)

    def test_attempt_cap_five(self):
        now = T0
        for attempt in range(1, 6):
            f = self.claim(run=f"run-{attempt}", now=now)
            self.assertIsNotNone(f, f"attempt {attempt} should claim")
            self.fail(f, now + 1, error="ui timeout", error_code="UI_TIMEOUT")
            now += 1000  # always past backoff
        # attempt == 5 exhausted (contract: retry only while attempt < 5).
        self.assertEqual(self.led.status("t1", SHA, 1)["attempt"], 5)
        self.assertIsNone(self.claim(run="run-6", now=now))

    def test_unknown_error_code_fails_closed(self):
        f1 = self.claim()
        self.fail(f1, T0 + 1, error="???", error_code="SOMETHING_NEW")
        self.assertFalse(self.led.status("t1", SHA, 1)["retryable"])
        self.assertIsNone(self.claim(run="run-2", now=T0 + 10**7))

    def test_explicit_retryable_false_overrides_default(self):
        f1 = self.claim()
        self.fail(f1, T0 + 1, error="ui timeout", error_code="UI_TIMEOUT",
                  retryable=False)
        self.assertIsNone(self.claim(run="run-2", now=T0 + 10**7))

    def test_submission_unknown_code_never_retryable(self):
        f1 = self.claim()
        self.fail(f1, T0 + 1, error="maybe sent",
                  error_code="SUBMISSION_UNKNOWN", retryable=True)
        st = self.led.status("t1", SHA, 1)
        self.assertEqual((st["phase"], st["retryable"]),
                         ("submission_unknown", False))
        self.assertIsNone(self.claim(run="run-2", now=T0 + 10**7))

    def test_failure_after_submitted_blocks_auto_claim(self):
        # Even a retryable writeback error must not re-claim for a fresh
        # UI submission: the message is already submitted.
        f1 = self.claim()
        self.led.mark_submission_started("t1", SHA, 1, f1, now=T0 + 1)
        self.led.mark_submitted("t1", SHA, 1, f1, now=T0 + 2)
        self.fail(f1, T0 + 3, error="push failed",
                  error_code="GITHUB_WRITE_FAILED")
        self.assertFalse(self.led.status("t1", SHA, 1)["retryable"])
        self.assertIsNone(self.claim(run="run-2", now=T0 + 10**7))

    def test_attempt_cap_also_gates_expired_takeover(self):
        # Repeated pre-click crashes still consume the attempt budget.
        now = T0
        for attempt in range(1, 6):
            f = self.claim(run=f"run-{attempt}", now=now, lease=10)
            self.assertIsNotNone(f)
            now += 11  # lease expires, never submitted
        self.assertIsNone(self.claim(run="run-6", now=now))

    def test_legacy_error_string_classified(self):
        # Pre-Rev2 callers pass only error="ui_timeout".
        f1 = self.claim()
        self.fail(f1, T0 + 1, error="ui_timeout")
        st = self.led.status("t1", SHA, 1)
        self.assertEqual((st["error_code"], st["retryable"]),
                         ("UI_TIMEOUT", True))
        self.assertIsNone(self.claim(run="run-2", now=T0 + 2))  # backoff
        self.assertEqual(self.claim(run="run-2", now=T0 + 100), 2)


OLD_SCHEMA = """CREATE TABLE processed_tasks(
    task_id TEXT, delivery_sha TEXT, review_round INTEGER,
    state TEXT, fencing INTEGER, lease_until REAL,
    run_id TEXT, result_ref TEXT, last_error TEXT, updated_at TEXT,
    PRIMARY KEY(task_id, delivery_sha, review_round))"""


def make_legacy_db(path):
    db = sqlite3.connect(path)
    db.execute(OLD_SCHEMA)
    db.executemany("INSERT INTO processed_tasks VALUES(?,?,?,?,?,?,?,?,?,?)", [
        ("t-claimed", SHA, 1, "claimed", 1, T0 + 10, "run-old", None, None, "x"),
        ("t-failed", SHA, 1, "failed", 1, T0 + 10, "run-old", None, "ui_timeout", "x"),
        ("t-done", SHA, 1, "done", 1, T0 + 10, "run-old", "REVIEWS/x.md", None, "x"),
    ])
    db.commit()
    db.close()


class LegacyMigration(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Path(self.dir.name) / "ledger.sqlite"
        make_legacy_db(self.db)

    def tearDown(self):
        self.dir.cleanup()

    def test_legacy_rows_fail_closed_and_reopen_idempotent(self):
        led = TaskLedger(self.db)
        # Legacy claimed/failed rows carry no phase proof: never auto-claim.
        self.assertIsNone(led.claim("t-claimed", SHA, 1, "run-2", now=T0 + 10**6))
        self.assertIsNone(led.claim("t-failed", SHA, 1, "run-2", now=T0 + 10**6))
        self.assertIsNone(led.claim("t-done", SHA, 1, "run-2", now=T0 + 10**6))
        self.assertEqual(led.status("t-claimed", SHA, 1)["phase"], "legacy_unknown")
        self.assertEqual(led.status("t-done", SHA, 1)["phase"], "done")
        # New tasks still work on the migrated DB; reopening is a no-op.
        self.assertEqual(led.claim("t-new", SHA, 1, "run-2", now=T0), 1)
        led2 = TaskLedger(self.db)
        self.assertEqual(led2.status("t-new", SHA, 1)["phase"],
                         "claimed_not_submitted")

    def test_concurrent_first_upgrade_no_race(self):
        # C-1 lesson: many connections upgrading an old-schema DB at once
        # must not die on duplicate-column ALTERs.
        errors = []
        barrier = threading.Barrier(8)

        def open_ledger():
            try:
                barrier.wait(timeout=10)
                led = TaskLedger(self.db)
                assert led.status("t-done", SHA, 1)["phase"] == "done"
            except Exception as e:  # noqa: BLE001 - collected and asserted
                errors.append(e)

        threads = [threading.Thread(target=open_ledger) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])

    def test_concurrent_process_first_upgrade_no_race(self):
        code = ("import sys; sys.path.insert(0, %r);"
                "from runner_state import TaskLedger;"
                "led=TaskLedger(%r);"
                "assert led.status('t-done', %r, 1)['phase'] == 'done'"
                % (str(Path(__file__).resolve().parents[1]), str(self.db), SHA))
        procs = [subprocess.Popen([sys.executable, "-c", code],
                                  stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
                 for _ in range(4)]
        for p in procs:
            _, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err)


if __name__ == "__main__":
    unittest.main()
