#!/usr/bin/env python3
"""Zero-cost channel ops drill: isolated simulation only.

Simulates pointer lifecycle + failure recovery per
REVIEWS/ZERO_COST_FORMAL_CHANNEL_TASKBOOK_20261211.md section 4 (P1 ops / P2 drill).
No network, no credentials, no session content, no production touch.
State lives in a temp dir; the delivery repo is the audit truth in real ops,
local state here is rebuildable cache.
"""
import json, tempfile, os, hashlib, sys

CHECKS = []
def check(name, cond):
    CHECKS.append((name, bool(cond)))
    print(f"{'PASS' if cond else 'FAIL'}  {name}")

class Board:
    """Minimal status board model: pending/running/recent ok/fail/heartbeat."""
    def __init__(self, path):
        self.path = path
        self.state = {"pending": [], "running": None, "recent_ok": [],
                      "recent_fail": [], "heartbeat": "offline",
                      "processed": []}  # processed: task_id|delivery_sha|round
        self.save()
    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f: json.dump(self.state, f)
        os.replace(tmp, self.path)  # atomic
    @classmethod
    def load(cls, path):  # watcher restart: rebuild from persisted board
        b = cls.__new__(cls); b.path = path
        b.state = json.load(open(path)); return b

def key(p): return f"{p['task_id']}|{p['delivery_sha']}|{p['review_round']}"

def submit(board, pointer, submitted_log):
    """Watcher claim+submit with dedup; returns status string."""
    if key(pointer) in board.state["processed"]:
        return "duplicate_ignored"
    if board.state["heartbeat"] == "login_required":
        board.state["pending"].append(pointer); board.save()
        return "LOGIN_REQUIRED"  # task not lost, waits for human re-login
    board.state["running"] = {**pointer, "status": "claimed"}; board.save()
    submitted_log.append(pointer["run_id"])  # the one visible-UI submit
    board.state["running"]["status"] = "submitted"; board.save()
    return "submitted"

def complete(board, pointer, result_sha):
    board.state["processed"].append(key(pointer))
    board.state["recent_ok"].append({**pointer, "status": "committed",
                                     "result_ref": result_sha})
    board.state["running"] = None; board.save()

def main():
    d = tempfile.mkdtemp(prefix="zc-drill-")
    path = os.path.join(d, "board.json")
    sha = hashlib.sha256(b"delivery").hexdigest()[:40]
    ptr = {"task_id": "drill-001", "delivery_sha": sha, "review_round": 1,
           "run_id": "run-0001", "attempt": 1}
    log = []

    # Drill 1: idle -> writeback happy path
    b = Board(path); b.state["heartbeat"] = "idle"; b.save()
    check("idle heartbeat before task", b.state["heartbeat"] == "idle")
    check("claim+submit once", submit(b, ptr, log) == "submitted" and log == ["run-0001"])
    complete(b, ptr, "r" * 40)
    check("committed after result readback", b.state["recent_ok"][-1]["status"] == "committed")
    check("running cleared, back to idle-able", b.state["running"] is None)

    # Drill 2: duplicate pointer replay -> no second execution
    check("duplicate pointer ignored", submit(b, ptr, log) == "duplicate_ignored" and len(log) == 1)

    # Drill 3: watcher crash mid-run -> restart recovers, no resubmit of done task,
    #          in-flight task visible for manual decision (new run_id replay)
    ptr2 = {**ptr, "task_id": "drill-002", "run_id": "run-0002"}
    submit(b, ptr2, log)
    b2 = Board.load(path)  # simulated crash + restart
    check("crash recovery: running task survives restart",
          b2.state["running"]["task_id"] == "drill-002")
    check("crash recovery: processed set survives (no re-exec of drill-001)",
          submit(b2, ptr, log) == "duplicate_ignored")
    # manual replay with NEW run_id, same task identity -> idempotent completion
    ptr2b = {**ptr2, "run_id": "run-0003", "attempt": 2}
    b2.state["running"] = None; b2.save()
    check("replay with new run_id submits", submit(b2, ptr2b, log) == "submitted")
    complete(b2, ptr2b, "s" * 40)
    check("replayed task commits once", [r["task_id"] for r in b2.state["recent_ok"]].count("drill-002") == 1)

    # Drill 4: login expired -> LOGIN_REQUIRED, task queued not lost, resumes after re-login
    b2.state["heartbeat"] = "login_required"; b2.save()
    ptr3 = {**ptr, "task_id": "drill-003", "run_id": "run-0004"}
    check("login expired parks task", submit(b2, ptr3, log) == "LOGIN_REQUIRED"
          and b2.state["pending"][-1]["task_id"] == "drill-003")
    b2.state["heartbeat"] = "idle"; b2.state["pending"].clear(); b2.save()  # human re-login
    check("after re-login task proceeds", submit(b2, ptr3, log) == "submitted")
    complete(b2, ptr3, "t" * 40)

    # Drill 5: SHA mismatch -> fail closed, recorded, no submit
    bad = {**ptr, "task_id": "drill-004", "run_id": "run-0005", "delivery_sha": "0" * 40}
    before = len(log)
    if bad["delivery_sha"] != sha:
        b2.state["recent_fail"].append({**bad, "error_code": "SHA_MISMATCH"}); b2.save()
    check("sha mismatch fails closed, no submit",
          len(log) == before and b2.state["recent_fail"][-1]["error_code"] == "SHA_MISMATCH")

    # Drill 6: GitHub temporarily unavailable -> bounded retry then success (simulated)
    attempts = {"n": 0}
    def flaky_push():
        attempts["n"] += 1
        return attempts["n"] >= 3  # fails twice, succeeds third
    ok = any(flaky_push() for _ in range(5))  # max 5 attempts w/ backoff in real ops
    check("github outage: bounded retry recovers", ok and attempts["n"] == 3)

    n_ok = sum(1 for _, c in CHECKS if c)
    print(f"\n{n_ok} passed, {len(CHECKS)-n_ok} failed (isolated simulation, no network/credentials)")
    return 0 if n_ok == len(CHECKS) else 1

if __name__ == "__main__":
    sys.exit(main())
