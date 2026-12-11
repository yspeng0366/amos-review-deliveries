#!/usr/bin/env python3
"""Batch4 Rev7: closed turn set + all assertions computed from raw rows.

Input: evidence/cue_expansion_batch4_rev7_evidence.json
(raw adapter_turns global rows, dispatches/events rows for children,
task objective/result rows, provider windows newest-first).
No precomputed counts/booleans are read; everything is derived here.
"""
import copy, json, os, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
EV = json.load(open(os.path.join(HERE, "cue_expansion_batch4_rev7_evidence.json")))
ALLOWED_TURN_STATUS = {"delivered", "deferred"}


def check(ev):
    problems = []
    maps = ev["mappings"]
    children = [m["child"] for m in maps]
    if len(set(children)) != len(children):
        problems.append("duplicate child in mappings")
    turns_global = ev["turns_global"]
    # closed turn set for mapped children
    turns_children = [t for t in turns_global if t["amos_task_id"] in children]
    for t in turns_children:
        if t["delivery_status"] not in ALLOWED_TURN_STATUS:
            problems.append(f"turn {t['id']} unknown/unallowed status {t['delivery_status']}")
        if t["delivery_status"] != "delivered" and "request_id" in (t["detail"] or {}):
            problems.append(f"non-delivered turn {t['id']} carries request_id")
    # any turn explicitly scoped to children must belong to a mapped child
    for t in ev.get("turns_scoped_extra", []):
        if t["amos_task_id"] not in children:
            problems.append(f"scoped turn {t['id']} child outside mappings")
        turns_children.append(t)
        if t["delivery_status"] not in ALLOWED_TURN_STATUS:
            problems.append(f"scoped turn {t['id']} unallowed status {t['delivery_status']}")
    # global request_id counts computed from raw rows
    rid_counts = Counter((t["detail"] or {}).get("request_id")
                         for t in turns_global if (t["detail"] or {}).get("request_id"))
    tasks = {k["task_id"]: k for k in ev["tasks"]}
    dispatches = ev["dispatches_children"]
    events = ev["events_children"]
    # defer pairing from raw event rows, typed
    defer_events = [e for e in events if e["event_type"] == "dispatch_deferred_conversation_busy"]
    used_defer = set()
    for m in maps:
        child, ticket = m["child"], m["ticket"]
        other = [x["ticket"] for x in maps if x["child"] != child]
        # dispatch rows: exactly one, completed, id==child (PK), provider match
        ds = [d for d in dispatches if d["task_id"] == child]
        if len(ds) != 1 or ds[0]["submit_status"] != "completed":
            problems.append(f"{child} dispatch rows {[(d['task_id'], d['submit_status']) for d in ds]}")
        elif ds[0]["provider_ref"] != m["provider_ref"] or ds[0]["agent_id"] != "cue":
            problems.append(f"{child} dispatch provider/agent mismatch")
        # turns per child: delivered exactly 1; deferred only with typed pairing
        ct = [t for t in turns_children if t["amos_task_id"] == child]
        dl = [t for t in ct if t["delivery_status"] == "delivered"]
        if len(dl) != 1:
            problems.append(f"{child} delivered turns {len(dl)}")
        else:
            rid = (dl[0]["detail"] or {}).get("request_id")
            if not rid or rid_counts[rid] != 1:
                problems.append(f"{child} request_id {rid} global count {rid_counts[rid]}")
            if dl[0]["provider_ref"] != m["provider_ref"]:
                problems.append(f"{child} delivered turn provider mismatch")
        for t in [x for x in ct if x["delivery_status"] == "deferred"]:
            if (t["detail"] or {}).get("reason") != "conversation_busy":
                problems.append(f"deferred {t['id']} reason mismatch")
            import datetime
            cands = []
            for e in defer_events:
                if e["task_id"] != child or e["id"] in used_defer:
                    continue
                at_ms = int(datetime.datetime.fromisoformat(e["created_at"]).timestamp() * 1000)
                if abs(at_ms - t["submitted_ms"]) <= 5000:
                    cands.append(e)
            if len(cands) != 1:
                problems.append(f"deferred {t['id']} typed pairing candidates={len(cands)}")
            else:
                used_defer.add(cands[0]["id"])
        # event counts computed from raw rows
        ec = Counter(e["event_type"] for e in events if e["task_id"] == child)
        for typ in ("submitted", "dispatched", "adapter_succeeded"):
            if ec[typ] != 1:
                problems.append(f"{child} event {typ} count {ec[typ]}")
        # submitted event request_id must equal delivered turn request_id (逐值绑定)
        subs = [e for e in events if e["task_id"] == child and e["event_type"] == "submitted"]
        if len(subs) == 1 and len(dl) == 1:
            sdetail = subs[0].get("detail") or {}
            srid = (sdetail.get("detail") or {}).get("request_id")
            trid = (dl[0]["detail"] or {}).get("request_id")
            if not srid or srid != trid:
                problems.append(f"{child} submitted event request_id {srid} != delivered turn request_id {trid}")
            if sdetail.get("provider_ref") != m["provider_ref"]:
                problems.append(f"{child} submitted event provider_ref mismatch")
        # ticket binding from raw objective/result text
        k = tasks.get(child)
        if not k or ticket not in (k["objective"] or ""):
            problems.append(f"{child} ticket not in objective")
        summary = ((k or {}).get("result") or {}).get("summary") or ""
        if ticket not in summary:
            problems.append(f"{child} ticket not in result summary")
        for ot in other:
            if ot in (k["objective"] or "") or ot in summary:
                problems.append(f"{child} contains other ticket {ot}")
        if k and k["status"] != "succeeded":
            problems.append(f"{child} task status {k['status']}")
        # provider window newest-first, window[0] stopped semantics
        w = m["window_newest_first"]
        seq = [(x["type"], x["agent_status"]) for x in w]
        if seq != [("status_update", "stopped"), ("assistant_message", None),
                   ("status_update", "running"), ("user_message", None)]:
            problems.append(f"{ticket} window newest-first sequence {seq}")
        ts = [x["timestamp_ms"] for x in w]
        if ts != sorted(ts, reverse=True) or len(set(ts)) != len(ts):
            problems.append(f"{ticket} window timestamps not strictly decreasing")
    if len(used_defer) != len(defer_events):
        problems.append("unpaired typed defer events remain")
    # provider event ids globally unique
    ids = [x["id"] for m in maps for x in m["window_newest_first"]]
    if len(ids) != len(set(ids)):
        problems.append("provider window event ids not unique")
    return problems


if __name__ == "__main__":
    base = check(EV)
    print("wave1 problems:", base)
    assert base == []
    negs = {}
    e = copy.deepcopy(EV); e["turns_global"].append({"id": "x1", "agent_id": "cue", "provider_ref": "dTxmctzOmfzDs4dmjLqQ1N", "amos_task_id": EV["mappings"][0]["child"], "submitted_ms": 1, "delivery_status": "running", "detail": {}}); negs["extra-running-turn"] = e
    e = copy.deepcopy(EV); e["turns_global"].append({"id": "x2", "agent_id": "cue", "provider_ref": "dTxmctzOmfzDs4dmjLqQ1N", "amos_task_id": EV["mappings"][0]["child"], "submitted_ms": 1, "delivery_status": "failed", "detail": {"request_id": "zz"}}); negs["extra-failed-turn-with-rid"] = e
    e = copy.deepcopy(EV); e["turns_global"].append({"id": "x3", "agent_id": "cue", "provider_ref": "dTxmctzOmfzDs4dmjLqQ1N", "amos_task_id": EV["mappings"][0]["child"], "submitted_ms": 1, "delivery_status": "mystery", "detail": {}}); negs["unknown-status-turn"] = e
    e = copy.deepcopy(EV); e["turns_scoped_extra"] = [{"id": "x4", "amos_task_id": "outside-child", "delivery_status": "delivered", "detail": {"request_id": "yy"}}]; negs["outside-child-turn"] = e
    e = copy.deepcopy(EV); dup = copy.deepcopy([t for t in e["turns_global"] if t["delivery_status"] == "delivered" and t["amos_task_id"] == EV["mappings"][0]["child"]][0]); dup["id"] = "x5"; dup["amos_task_id"] = "someone-else"; e["turns_global"].append(dup); negs["duplicate-request-id-global"] = e
    e = copy.deepcopy(EV)
    for ev_ in e["events_children"]:
        if ev_["event_type"] == "dispatch_deferred_conversation_busy":
            ev_["event_type"] = "queued"
    negs["wrong-defer-type"] = e
    e = copy.deepcopy(EV); e["mappings"][0]["window_newest_first"] = list(reversed(e["mappings"][0]["window_newest_first"])); negs["chronological-window"] = e
    e = copy.deepcopy(EV); e["dispatches_children"].append(dict(e["dispatches_children"][0], submit_status="failed")); negs["extra-noncompleted-dispatch"] = e
    e = copy.deepcopy(EV); e["mappings"][0]["window_newest_first"], e["mappings"][1]["window_newest_first"] = e["mappings"][1]["window_newest_first"], e["mappings"][0]["window_newest_first"]
    # cross-ticket window swap alone is indistinguishable by shape; bind via user_message ts vs delivered submitted_ms
    negs["cross-ticket-window-swap"] = e
    # add window-to-turn time binding into check via monkey assertion here:
    def window_bound(ev):
        probs = []
        for m in ev["mappings"]:
            dl = [t for t in ev["turns_global"] if t["amos_task_id"] == m["child"] and t["delivery_status"] == "delivered"][0]
            user_ts = [x["timestamp_ms"] for x in m["window_newest_first"] if x["type"] == "user_message"][0]
            if not (0 <= user_ts - dl["submitted_ms"] <= 5000):
                probs.append(f"{m['ticket']} user_message not bound to delivered turn")
        return probs
    assert window_bound(EV) == []
    e = copy.deepcopy(EV)
    for ev_ in e["events_children"]:
        if ev_["event_type"] == "submitted" and ev_["task_id"] == EV["mappings"][0]["child"]:
            ev_["detail"]["detail"]["request_id"] = "00000000-0000-0000-0000-000000000000"
    negs["submitted-request-id-mismatch"] = e
    for name, ev_ in negs.items():
        got = check(ev_) + window_bound(ev_)
        assert got, f"{name} must FAIL"
        print(f"negative {name}: FAIL as required ({got[0]})")
    print(json.dumps({"wave1_pass": True, "negative_controls": len(negs),
                      "turn_set": "closed", "source": "raw rows"}))
