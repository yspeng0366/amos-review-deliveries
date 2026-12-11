#!/usr/bin/env python3
"""Isolated tests for watcher/runner_state.py (tmp dirs only, no network,
no browser, no session material). Run: python3 -m unittest discover
-s watcher/tests -p test_runner_state.py -v  (from repo root)"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner_state import (SerialLock, TaskLedger, heartbeat_state,
                          is_online, write_heartbeat)

SHA = "a" * 40


class Heartbeat(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(heartbeat_state("logged_in"), "idle")
        self.assertEqual(heartbeat_state("logged_in", busy=True), "busy")
        self.assertEqual(heartbeat_state("logged_out"), "login_required")
        self.assertEqual(heartbeat_state("dead"), "offline")
        self.assertEqual(heartbeat_state("unknown"), "degraded")
        self.assertEqual(heartbeat_state("garbage"), "degraded")

    def test_stale_probe_is_degraded_not_idle(self):
        self.assertEqual(
            heartbeat_state("logged_in", probe_age_seconds=901), "degraded")
        self.assertEqual(
            heartbeat_state("logged_in", probe_age_seconds=900), "idle")

    def test_online_umbrella(self):
        for s in ("online", "idle", "busy"):
            self.assertTrue(is_online(s))
        for s in ("login_required", "degraded", "offline"):
            self.assertFalse(is_online(s))

    def test_atomic_write_and_validation(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "status.json"
            rec = write_heartbeat(p, "busy", current_task="t1")
            self.assertEqual(json.loads(p.read_text()), rec)
            self.assertFalse(Path(str(p) + ".tmp").exists())
            with self.assertRaises(ValueError):
                write_heartbeat(p, "logged_in")  # probe vocab != heartbeat


class SerialLockTest(unittest.TestCase):
    def test_second_instance_refused_then_released(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = SerialLock(Path(d) / "run.lock"), SerialLock(Path(d) / "run.lock")
            self.assertTrue(a.acquire())
            self.assertFalse(b.acquire())  # single-task serial
            a.release()
            self.assertTrue(b.acquire())
            b.release()

    def test_lock_released_on_holder_death(self):
        # Crash recovery: holder process dies without release -> OS drops
        # the flock, next runner can start (simulated restart).
        with tempfile.TemporaryDirectory() as d:
            lock = Path(d) / "run.lock"
            code = ("import sys; sys.path.insert(0, %r);"
                    "from runner_state import SerialLock;"
                    "l=SerialLock(%r); assert l.acquire();"
                    "import os; os._exit(70)"  # death, no release
                    % (str(Path(__file__).resolve().parents[1]), str(lock)))
            r = subprocess.run([sys.executable, "-c", code])
            self.assertEqual(r.returncode, 70)
            nxt = SerialLock(lock)
            self.assertTrue(nxt.acquire())
            nxt.release()


def drive_to_replied(led, task, sha, rnd, fencing, now=None):
    # Rev3 B-4: success finish only from replied.
    kw = {} if now is None else {"now": now}
    assert led.mark_submission_started(task, sha, rnd, fencing, **kw)
    assert led.mark_submitted(task, sha, rnd, fencing, **kw)
    assert led.mark_replied(task, sha, rnd, fencing, **kw)


class Ledger(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Path(self.dir.name) / "ledger.sqlite"

    def tearDown(self):
        self.dir.cleanup()

    def test_replay_after_done_never_reclaims(self):
        led = TaskLedger(self.db)
        f = led.claim("t1", SHA, 1, "run-1")
        self.assertEqual(f, 1)
        drive_to_replied(led, "t1", SHA, 1, f)
        self.assertTrue(led.finish("t1", SHA, 1, f, result_ref="REVIEWS/x.md"))
        self.assertIsNone(led.claim("t1", SHA, 1, "run-2"))  # replay
        # Same task, new round or new SHA is a different task version.
        self.assertEqual(led.claim("t1", SHA, 2, "run-3"), 1)
        self.assertEqual(led.claim("t1", "b" * 40, 1, "run-4"), 1)

    def test_live_claim_blocks_second_runner(self):
        led = TaskLedger(self.db)
        self.assertEqual(led.claim("t1", SHA, 1, "run-1", now=1000.0), 1)
        self.assertIsNone(led.claim("t1", SHA, 1, "run-2", now=1001.0))

    def test_expired_claim_takeover_fences_stale_holder(self):
        # Simulated crash: claim, holder dies, lease expires, new run
        # takes over; stale holder's late finish must be rejected.
        led = TaskLedger(self.db)
        f1 = led.claim("t1", SHA, 1, "run-1", lease_seconds=10, now=1000.0)
        f2 = led.claim("t1", SHA, 1, "run-2", lease_seconds=10, now=1011.0)
        self.assertEqual((f1, f2), (1, 2))
        self.assertFalse(led.finish("t1", SHA, 1, f1, result_ref="stale",
                                    now=1012.0))
        drive_to_replied(led, "t1", SHA, 1, f2, now=1012.0)
        self.assertTrue(led.finish("t1", SHA, 1, f2, result_ref="fresh",
                                   now=1012.0))
        self.assertEqual(led.status("t1", SHA, 1)["result_ref"], "fresh")

    def test_failed_task_retryable_done_is_not(self):
        # Rev2 B-2: retryable pre-submission failure reclaims only after
        # its persisted backoff (next_retry_at), not immediately.
        led = TaskLedger(self.db)
        f = led.claim("t1", SHA, 1, "run-1", now=1000.0)
        self.assertTrue(led.finish("t1", SHA, 1, f, error="ui_timeout",
                                   now=1001.0))
        self.assertIsNone(led.claim("t1", SHA, 1, "run-2", now=1002.0))
        self.assertEqual(led.claim("t1", SHA, 1, "run-2", now=1031.0), 2)

    def test_dedup_survives_restart(self):
        # New process object on same DB file = watcher restart.
        led = TaskLedger(self.db)
        f = led.claim("t1", SHA, 1, "run-1")
        drive_to_replied(led, "t1", SHA, 1, f)
        self.assertTrue(led.finish("t1", SHA, 1, f, result_ref="REVIEWS/x.md"))
        led2 = TaskLedger(self.db)
        self.assertIsNone(led2.claim("t1", SHA, 1, "run-2"))
        self.assertEqual(led2.status("t1", SHA, 1)["state"], "done")


if __name__ == "__main__":
    unittest.main()
