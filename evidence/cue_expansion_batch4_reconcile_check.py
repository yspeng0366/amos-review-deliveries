#!/usr/bin/env python3
"""Revised wave reconciliation (batch4 Rev3): task-level and wave-level pass
recorded separately; deferred turn rows must pair 1:1 with defer events and
produce no provider execution."""
import json, sys

def check_wave(tasks, delta):
    """tasks: list of dicts with dispatches/turns/events/provider counts.
    Returns (task_results, wave_problems)."""
    results = []
    for t in tasks:
        problems = []
        if t["dispatch_completed"] != 1:
            problems.append(f"dispatch_completed={t['dispatch_completed']}")
        if t["delivered_turns"] != 1:
            problems.append(f"delivered_turns={t['delivered_turns']}")
        if t["deferred_turns"] != t["defer_events"]:
            problems.append(f"deferred_turns={t['deferred_turns']} != defer_events={t['defer_events']}")
        if t["submitted_events"] != 1:
            problems.append(f"submitted_events={t['submitted_events']}")
        if t["provider_user"] != 1 or t["provider_assistant"] != 1:
            problems.append(f"provider {t['provider_user']}/{t['provider_assistant']}")
        if t["db_parent"] != "succeeded" or t["db_child"] != "succeeded":
            problems.append("db terminal not succeeded")
        results.append({"index": t["index"], "task_pass": not problems, "problems": problems})
    n = len(tasks)
    wave_problems = []
    expect = {"tasks": 2 * n, "dispatches": n, "delivered": n, "succeeded": 2 * n,
              "unknown": 0, "in_flight": 0}
    for k, v in expect.items():
        if delta.get(k) != v:
            wave_problems.append(f"delta {k}={delta.get(k)} != {v}")
    deferred_total = sum(t["deferred_turns"] for t in tasks)
    if delta.get("turns") != n + deferred_total:
        wave_problems.append(f"delta turns={delta.get('turns')} != delivered {n} + deferred {deferred_total}")
    return results, wave_problems

def rows_from_ledger(ledger):
    rows = []
    for t in ledger["tasks"]:
        ch = t["detail_final"]["children"][0]
        events = [e.split("|")[0] for e in ch["events"]]
        rows.append({
            "index": t["index"],
            "dispatch_completed": sum(1 for d in ch["dispatches"] if d.endswith("|completed")),
            "delivered_turns": sum(1 for x in ch["turns"] if x.endswith("|delivered")),
            "deferred_turns": sum(1 for x in ch["turns"] if x.endswith("|deferred")),
            "defer_events": events.count("dispatch_deferred_conversation_busy"),
            "submitted_events": events.count("submitted"),
            "provider_user": t["provider_scan_final"]["user_count"],
            "provider_assistant": t["provider_scan_final"]["assistant_count"],
            "db_parent": t["detail_final"]["parent"]["status"],
            "db_child": ch["status"],
        })
    return rows

if __name__ == "__main__":
    ledger = json.load(open(sys.argv[1]))
    rows = rows_from_ledger(ledger)
    results, wave_problems = check_wave(rows, ledger["waves"][0]["global_delta"])
    print(json.dumps({"task_results": results, "wave_problems": wave_problems,
                      "wave_pass": not wave_problems and all(r["task_pass"] for r in results)},
                     ensure_ascii=False, indent=1))
    # negative controls
    bad = [dict(r) for r in rows]
    bad[1]["defer_events"] = 0
    r2, w2 = check_wave(bad, ledger["waves"][0]["global_delta"])
    assert not r2[1]["task_pass"], "deferred without defer event must fail"
    bad2 = [dict(r) for r in rows]
    bad2[0]["provider_user"] = 2
    r3, _ = check_wave(bad2, ledger["waves"][0]["global_delta"])
    assert not r3[0]["task_pass"], "duplicate provider user_message must fail"
    print("negative controls: deferred-without-event FAIL ok; duplicate-provider FAIL ok")
