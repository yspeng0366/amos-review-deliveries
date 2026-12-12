#!/usr/bin/env python3
"""Offline model: Cue waiting_user result-recovery gap (2026-12-12).

Models current worker rules (source_snapshot/app/worker.py) vs proposed fix.
No network, no credentials, no re-dispatch: submit_count must stay 1.
"""
PASS = 0
def check(name, cond):
    global PASS
    assert cond, f"FAIL {name}"
    PASS += 1
    print(f"ok {name}")

TERMINAL = {"succeeded", "failed", "cancelled"}
# --- current rules (as shipped) ---
def cur_safe_ack(s): return s in TERMINAL | {"waiting_user", "waiting_external", "unknown", "missing"}
CUR_RESCHEDULABLE = ("queued", "dispatched", "running", "verifying")
CUR_REQUEUE = {"dispatched", "running", "verifying", "unknown"}  # + dispatch record

# --- proposed fix ---
def fix_reschedulable(task):
    # waiting_user WITH a dispatch record = already submitted; poll-only
    # recovery may continue. Without a record it must never auto-drive.
    return task["status"] in CUR_RESCHEDULABLE or (
        task["status"] == "waiting_user" and task.get("dispatch_record")
        and task.get("recovery_polls", 0) < task.get("recovery_cap", 30))
def fix_requeue(task):
    return fix_reschedulable(task) and task["status"] not in TERMINAL

def waiting_kind(events, marker_ms=None):
    """Fixed: only waiting events at/after this turn's submission marker
    count; a stale waiting status_update from an earlier turn in the
    reused main conversation must not classify this turn."""
    for ev in events:  # newest first
        if ev.get("type") != "status_update":
            continue
        if marker_ms is not None and ev.get("ts", 0) < marker_ms:
            continue
        su = ev.get("status_update") or {}
        if su.get("agent_status") != "waiting":
            return None
        return (su.get("status_detail") or {}).get("waiting_for_event_type") or "unknown_waiting"
    return None

def recover(task, provider):
    """One poll-only recovery cycle. Never submits."""
    assert task["submit_count"] == 1, "recovery must never re-dispatch"
    if task["status"] in TERMINAL:
        return task["status"]  # exactly-once: terminal is a no-op
    task["recovery_polls"] = task.get("recovery_polls", 0) + 1
    if provider["status"] == "stopped" and provider.get("marker_reply"):
        task["status"] = "succeeded"
        task["terminal_transitions"] = task.get("terminal_transitions", 0) + 1
        task["result"] = provider["marker_reply"]
    elif task["recovery_polls"] >= task.get("recovery_cap", 30):
        task["status"] = "waiting_user"  # genuine ask: park for user, no fake success
        task["needs_user"] = True
    return task["status"]

# 1. reproduce the gap under current rules
check("current: waiting_user is safe-ack (queue entry dropped)",
      cur_safe_ack("waiting_user"))
check("current: waiting_user not reschedulable",
      "waiting_user" not in CUR_RESCHEDULABLE)
check("current: startup requeue excludes waiting_user",
      "waiting_user" not in CUR_REQUEUE)

# 2. fixed rules recover the already-replied task exactly once
t = {"status": "waiting_user", "dispatch_record": True, "submit_count": 1,
     "recovery_polls": 0, "recovery_cap": 30}
check("fix: waiting_user+dispatch_record reschedulable", fix_reschedulable(t))
check("fix: waiting_user+dispatch_record requeued on startup", fix_requeue(t))
provider = {"status": "stopped", "marker_reply": "5-item list + ticket marker"}
check("fix: recovery poll collects replied result -> succeeded",
      recover(t, provider) == "succeeded" and "ticket marker" in t["result"])
check("fix: second recovery is no-op (exactly once)",
      recover(t, provider) == "succeeded" and t["terminal_transitions"] == 1)
check("fix: submit_count still 1 (no re-dispatch)", t["submit_count"] == 1)
check("fix: terminal task not requeued", not fix_requeue(t))

# 3. waiting_user without dispatch record never auto-drives
t2 = {"status": "waiting_user", "dispatch_record": False, "submit_count": 0}
check("fix: no dispatch record -> not reschedulable", not fix_reschedulable(t2))

# 4. genuine AskUser waiting: capped polls park for user, never fake success
t3 = {"status": "waiting_user", "dispatch_record": True, "submit_count": 1,
      "recovery_polls": 0, "recovery_cap": 3}
for _ in range(3):
    recover(t3, {"status": "waiting", "marker_reply": None})
check("fix: genuine waiting parks needs_user after cap",
      t3["status"] == "waiting_user" and t3.get("needs_user") is True)
check("fix: capped task stops rescheduling", not fix_reschedulable(t3))

# 5. stale waiting event from earlier turn must not classify this turn
events = [
    {"type": "status_update", "ts": 2000,
     "status_update": {"agent_status": "stopped"}},
    {"type": "status_update", "ts": 500,
     "status_update": {"agent_status": "waiting",
                       "status_detail": {"waiting_for_event_type": "AskUser"}}},
]
check("fix: stale pre-marker waiting ignored",
      waiting_kind(events, marker_ms=1000) is None)
check("fix: in-window waiting still detected",
      waiting_kind([dict(events[1], ts=1500)], marker_ms=1000) == "AskUser")

print(f"{PASS} passed")
