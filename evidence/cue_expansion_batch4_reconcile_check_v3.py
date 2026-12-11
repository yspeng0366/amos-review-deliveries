#!/usr/bin/env python3
"""Batch4 Rev5 reconciliation (responds to r4 REVISE 7abff8b).

Fixes vs v2:
1. Window order: adapter manus_cue.py _fetch_messages() returns
   _sort_events(events) = newest-first by timestamp (provider raw order
   is never trusted); window = [ev for ev in events if ts >= marker]
   preserves that order, and _classify reads newest = window[0].
   This script therefore takes windows in newest-first order (the
   adapter's actual input order), replicates the marker filter and the
   window[0] stopped semantics, and constructs every negative control
   in the same order. Chronological (v2) order is a negative control.
2. Unique mapping: stable IDs for child -> delivered turn -> dispatch
   (dispatches PK is task_id, so dispatch_id == child) -> request_id
   (global turn count) -> provider ticket/window (ticket in child
   objective+result, window event IDs). Extra dispatches of ANY status
   and extra turns are checked, not only completed/delivered counts.
3. Defer pairing requires event type == dispatch_deferred_conversation_busy,
   with a same-child same-window wrong-type negative control.
4. Input is the sibling evidence JSON (hash-bound in the Rev5 manifest);
   this script + its full output + that input are manifest-consistent.

Usage: python3 cue_expansion_batch4_reconcile_check_v3.py [evidence.json]
"""
import copy
import json
import sys
from collections import Counter
from pathlib import Path

DEFER_TYPE = "dispatch_deferred_conversation_busy"
EXPECTED_WINDOW = [("status_update", "stopped"), ("assistant_message", None),
                   ("status_update", "running"), ("user_message", None)]


def adapter_sort(events):
    """manus_cue._sort_events: newest first, no-timestamp last."""
    return sorted(events, key=lambda e: (e.get("timestamp_ms") is None,
                                         -(e.get("timestamp_ms") or 0)))


def check(ev):
    problems = []
    maps = ev["mappings"]
    turns = ev["turns_all_for_children"]
    dispatches = ev["dispatches_all_for_children"]
    defer_events = ev["defer_events"]

    # --- unique mapping: every stable ID used exactly once across wave1
    for field in ("ticket", "child", "dispatch_id", "delivered_turn_id", "request_id"):
        vals = [m[field] for m in maps]
        if len(vals) != len(set(vals)):
            problems.append(f"mapping {field} not unique: {vals}")
    window_event_ids = [e["id"] for m in maps for e in m["window_newest_first"]]
    if len(window_event_ids) != len(set(window_event_ids)):
        problems.append("provider window event ids not globally unique")

    # --- dispatches: exactly one per child, ANY status; no extras
    if len(dispatches) != len(maps):
        problems.append(f"dispatch rows {len(dispatches)} != children {len(maps)}")
    for m in maps:
        rows = [d for d in dispatches if d["child"] == m["child"]]
        if len(rows) != 1:
            problems.append(f"{m['ticket']} dispatch rows for child = {len(rows)}")
            continue
        d = rows[0]
        if d["dispatch_id"] != m["dispatch_id"] or d["dispatch_id"] != m["child"]:
            problems.append(f"{m['ticket']} dispatch_id != child (PK contract)")
        if d["status"] != "completed" or m["dispatch_status"] != "completed":
            problems.append(f"{m['ticket']} dispatch status {d['status']}")
        if d["provider_ref"] != m["provider_ref"] or d["agent_id"] != m["agent_id"]:
            problems.append(f"{m['ticket']} dispatch provider/agent mismatch")
    if any(d["status"] != "completed" for d in dispatches):
        problems.append("extra non-completed dispatch exists")
    if ev["dispatch_counts"] != {"total_for_two_children": len(maps),
                                  "non_completed_for_two_children": 0}:
        problems.append(f"dispatch_counts {ev['dispatch_counts']}")

    # --- turns: delivered exactly one per child, bound to mapping IDs
    for m in maps:
        child_turns = [t for t in turns if t["child"] == m["child"]]
        delivered = [t for t in child_turns if t["status"] == "delivered"]
        if len(delivered) != 1:
            problems.append(f"{m['ticket']} delivered turns = {len(delivered)}")
            continue
        t = delivered[0]
        if t["id"] != m["delivered_turn_id"]:
            problems.append(f"{m['ticket']} delivered turn id mismatch")
        if t["detail"].get("request_id") != m["request_id"]:
            problems.append(f"{m['ticket']} request_id mismatch turn vs mapping")
        if t["submitted_ms"] != m["submitted_ms"] or t["provider_ref"] != m["provider_ref"]:
            problems.append(f"{m['ticket']} turn marker/provider mismatch")
        if m["request_id_global_turn_count"] != 1:
            problems.append(f"{m['ticket']} request_id global turn count "
                            f"{m['request_id_global_turn_count']} != 1")
        # ticket binding to this child (and not the other ticket)
        if not (m["ticket_in_child_objective"] and m["ticket_in_child_result_summary"]):
            problems.append(f"{m['ticket']} ticket not bound in objective/result")
        if m["other_ticket_in_child_objective"] or m["other_ticket_in_child_result_summary"]:
            problems.append(f"{m['ticket']} other ticket also bound to child")
        ec = m["event_counts"]
        if (ec["submitted"], ec["dispatched"], ec["adapter_succeeded"]) != (1, 1, 1):
            problems.append(f"{m['ticket']} submitted/dispatched/adapter_succeeded {ec}")

    # --- deferred pairing: type is part of the candidate condition
    used = set()
    for t in [x for x in turns if x["status"] == "deferred"]:
        if t["detail"].get("reason") != "conversation_busy":
            problems.append(f"deferred {t['id']} reason != conversation_busy")
        if "request_id" in t["detail"]:
            problems.append(f"deferred {t['id']} carries request_id")
        cands = [e for e in defer_events
                 if e["type"] == DEFER_TYPE and e["child"] == t["child"]
                 and abs(e["at_ms"] - t["submitted_ms"]) <= 5000
                 and e["id"] not in used]
        if len(cands) != 1:
            problems.append(f"deferred {t['id']} typed pairing candidates={len(cands)}")
        else:
            used.add(cands[0]["id"])
    typed = [e for e in defer_events if e["type"] == DEFER_TYPE]
    if len(used) != len(typed) or len(defer_events) != len(typed):
        problems.append("unpaired or wrong-type defer events remain")

    # --- provider windows in adapter input order (newest-first)
    for m in maps:
        w = m["window_newest_first"]
        seq = [(e["type"], e["agent_status"]) for e in w]
        if seq != EXPECTED_WINDOW:
            problems.append(f"{m['ticket']} newest-first sequence {seq}")
        ts = [e["timestamp_ms"] for e in w]
        if ts != sorted(ts, reverse=True) or len(set(ts)) != len(ts):
            problems.append(f"{m['ticket']} timestamps not strictly decreasing")
        # adapter sort contract: any provider raw order re-sorts to this
        if adapter_sort(list(reversed(w))) != w:
            problems.append(f"{m['ticket']} adapter _sort_events does not yield window")
        # replicate adapter: marker filter preserves order, window[0] newest
        marker = m["submitted_ms"]
        window = [e for e in w if e["timestamp_ms"] >= marker]
        if window != w:
            problems.append(f"{m['ticket']} window events before turn marker")
            continue
        newest = window[0]
        if not (newest["type"] == "status_update" and newest["agent_status"] == "stopped"):
            problems.append(f"{m['ticket']} window[0] is not stopped: {newest}")
            continue
        running_ts = [e["timestamp_ms"] for e in window[1:]
                      if e["type"] == "status_update" and e["agent_status"] == "running"]
        activity = (all(newest["timestamp_ms"] > r for r in running_ts)
                    and (bool(running_ts) or any(
                        e["type"] == "assistant_message" for e in window[1:])))
        if not activity:
            problems.append(f"{m['ticket']} stopped without unambiguous in-window activity")
    return problems


def main():
    here = Path(__file__).resolve().parent
    candidates = [Path(sys.argv[1])] if len(sys.argv) > 1 else [
        here / "cue_expansion_batch4_rev5_evidence.json",
        Path("evidence/cue_expansion_batch4_rev5_evidence.json")]
    src = next(p for p in candidates if p.exists())
    ev = json.loads(src.read_text())
    print(f"input: {src.name}")
    for m in ev["mappings"]:
        w = m["window_newest_first"]
        print(f"map {m['ticket']} child={m['child']} dispatch={m['dispatch_id']}"
              f"({m['dispatch_status']}) turn={m['delivered_turn_id']}"
              f" request_id={m['request_id']} provider_ref={m['provider_ref']}"
              f" window[0]={w[0]['id']}/{w[0]['agent_status']}@{w[0]['timestamp_ms']}"
              f" window[-1]={w[-1]['id']}/{w[-1]['type']}@{w[-1]['timestamp_ms']}")
    base = check(ev)
    print("wave1 problems:", base)
    assert base == [], base

    def neg(name, mutate):
        e2 = copy.deepcopy(ev)
        mutate(e2)
        got = check(e2)
        assert got, f"negative control {name} must FAIL"
        print(f"negative {name}: FAIL as required ({got[0]})")

    # 1. chronological (v2) order: window[0] would be user_message
    neg("chronological-order", lambda e: e["mappings"][0].update(
        window_newest_first=list(reversed(e["mappings"][0]["window_newest_first"]))))
    # 2. missing stopped (drop window[0], same newest-first order)
    neg("missing-stopped", lambda e: e["mappings"][0].update(
        window_newest_first=e["mappings"][0]["window_newest_first"][1:]))
    # 3. stale stopped: stopped ts before running, position unchanged
    def stale(e):
        e["mappings"][0]["window_newest_first"][0]["timestamp_ms"] = 1797010751000
    neg("stale-stopped", stale)
    # 4. cross-ticket window swap (task2 marker excludes task1 window)
    def swap(e):
        a, b = e["mappings"]
        a["window_newest_first"], b["window_newest_first"] = \
            b["window_newest_first"], a["window_newest_first"]
    neg("cross-ticket-window-swap", swap)
    # 5. extra non-completed dispatch for a child
    def extra_dispatch(e):
        e["dispatches_all_for_children"].append(
            {"dispatch_id": "extra", "child": e["mappings"][0]["child"],
             "agent_id": "cue", "provider_ref": e["mappings"][0]["provider_ref"],
             "status": "intent"})
    neg("extra-noncompleted-dispatch", extra_dispatch)
    # 6. duplicate request_id across mappings / global count 2
    def dup_req(e):
        e["mappings"][1]["request_id"] = e["mappings"][0]["request_id"]
        e["mappings"][1]["request_id_global_turn_count"] = 2
    neg("duplicate-request-id", dup_req)
    # 7. wrong-type defer event, same child, same time window
    neg("wrong-type-defer-event", lambda e: e["defer_events"][0].update(type="queued"))
    # 8. mismatched-child defer pairing, count equal
    neg("mismatched-defer-child", lambda e: e["turns_all_for_children"][1].update(
        child=e["mappings"][0]["child"]))
    # 9. deferred turn carrying request_id (execution attempt)
    neg("deferred-with-request-id", lambda e: e["turns_all_for_children"][1]["detail"].update(
        request_id="x"))
    # 10. extra delivered turn for a child
    def extra_turn(e):
        t = copy.deepcopy(e["turns_all_for_children"][0])
        t["id"] = "f" * 32
        e["turns_all_for_children"].append(t)
    neg("extra-delivered-turn", extra_turn)

    print(json.dumps({"wave1_pass": True, "negative_controls": 10,
                      "window_order": "newest-first (adapter _sort_events)"},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
