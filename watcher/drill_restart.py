#!/usr/bin/env python3
"""P2 restart-recovery drill for the deployed runner state layer.

Real process death, not mocks: child processes claim tasks / hold the
serial lock and are SIGKILLed; a fresh process must then observe
  1. claimed_not_submitted + expired lease -> takeover, fencing +1
  2. submission_started + expired lease -> SUBMISSION_UNKNOWN, no claim
  3. done task replay -> claim refused (no second submission)
  4. serial lock held by live child -> refused; after SIGKILL -> free
Uses a throwaway DB/lock in a temp dir; never touches the live ledger.
Prints one JSON line per check; exit 0 only if all pass.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from runner_state import SerialLock, TaskLedger  # noqa: E402

SHA = "0" * 40
CHILD = """
import sys, time
sys.path.insert(0, {here!r})
from runner_state import SerialLock, TaskLedger
mode, db, lock_path = sys.argv[1], sys.argv[2], sys.argv[3]
led = TaskLedger(db)
if mode == "claim_unsubmitted":
    print(led.claim("drill-takeover", {sha!r}, 1, "run-drill-1",
                    lease_seconds=1), flush=True)
elif mode == "claim_started":
    f = led.claim("drill-unknown", {sha!r}, 1, "run-drill-2",
                  lease_seconds=1)
    print(led.mark_submission_started("drill-unknown", {sha!r}, 1, f),
          flush=True)
elif mode == "hold_lock":
    lk = SerialLock(lock_path)
    print(lk.acquire(), flush=True)
time.sleep(60)
""".format(here=HERE, sha=SHA)


def spawn(mode, db, lock_path):
    proc = subprocess.Popen(
        [sys.executable, "-c", CHILD, mode, db, lock_path],
        stdout=subprocess.PIPE, text=True)
    first = proc.stdout.readline().strip()
    return proc, first


def check(name, ok, detail):
    print(json.dumps({"check": name, "pass": bool(ok),
                      "detail": detail}, ensure_ascii=False))
    return bool(ok)


def main():
    results = []
    with tempfile.TemporaryDirectory(prefix="p2-drill-") as tmp:
        db = os.path.join(tmp, "ledger.db")
        lock_path = os.path.join(tmp, "runner.lock")

        # 1+2: children claim, then die hard (SIGKILL, no cleanup).
        p1, f1 = spawn("claim_unsubmitted", db, lock_path)
        p2, started = spawn("claim_started", db, lock_path)
        for proc in (p1, p2):
            proc.send_signal(signal.SIGKILL)
            proc.wait()
        results.append(check("children_claimed_then_killed",
                             f1 == "1" and started == "True",
                             f"fencing={f1} started={started}"))
        time.sleep(1.2)  # let both 1s leases expire

        led = TaskLedger(db)  # fresh process view = post-restart
        f_take = led.claim("drill-takeover", SHA, 1, "run-drill-3")
        st = led.status("drill-takeover", SHA, 1)
        results.append(check(
            "unsubmitted_takeover_after_restart",
            f_take == 2 and st["phase"] == "claimed_not_submitted"
            and st["attempt"] == 2,
            f"fencing={f_take} status={st}"))

        f_unknown = led.claim("drill-unknown", SHA, 1, "run-drill-4")
        st = led.status("drill-unknown", SHA, 1)
        results.append(check(
            "started_becomes_unknown_never_reclaimed",
            f_unknown is None and st["phase"] == "submission_unknown"
            and st["error_code"] == "SUBMISSION_UNKNOWN",
            f"claim={f_unknown} status={st}"))

        # 3: done replay refused.
        f = led.claim("drill-done", SHA, 1, "run-drill-5")
        led.mark_submission_started("drill-done", SHA, 1, f)
        led.mark_submitted("drill-done", SHA, 1, f)
        led.mark_replied("drill-done", SHA, 1, f)
        done = led.finish("drill-done", SHA, 1, f,
                          result_ref="REVIEWS/drill.md")
        replay = led.claim("drill-done", SHA, 1, "run-drill-6")
        results.append(check("done_replay_refused",
                             done and replay is None,
                             f"done={done} replay_claim={replay}"))

        # 4: serial lock across process death.
        p3, held = spawn("hold_lock", db, lock_path)
        mine = SerialLock(lock_path)
        refused = not mine.acquire()
        p3.send_signal(signal.SIGKILL)
        p3.wait()
        freed = mine.acquire()
        mine.release()
        results.append(check("serial_lock_death_releases",
                             held == "True" and refused and freed,
                             f"held={held} refused={refused} "
                             f"after_kill={freed}"))

    print(json.dumps({"drill": "restart_recovery",
                      "all_pass": all(results),
                      "checks": len(results)}))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
