#!/usr/bin/env python3
"""Batch4 Rev4 reconciliation: per-item deferred pairing, dispatch/execution
uniqueness, provider turn-window stopped verification, negative controls.
Inputs are embedded from read-only DB rows + provider window (Rev3 evidence)."""
import copy, json

# Read-only DB rows (2026-12-12 query, requester=cue-expansion-batch4)
TURNS = [
    {"id": "d64d340d66be44928e4b875f6aca6f14", "child": "bed43d150b5d4db895bbc6f3ef114e8e",
     "status": "delivered", "submitted_ms": 1797010750081, "detail": {"request_id": "1217f283-6271-4323-b372-0679c6300f99"}},
    {"id": "eadcfcee5fab44b5b2d3d1b5a4006d90", "child": "8280a8970039464794343983594aff85",
     "status": "deferred", "submitted_ms": 1797010758088, "detail": {"reason": "conversation_busy"}},
    {"id": "616e568fd38746609c23171f52fe02eb", "child": "8280a8970039464794343983594aff85",
     "status": "delivered", "submitted_ms": 1797010823800, "detail": {"request_id": "68ab2033-2341-4942-ae8f-e609156c978c"}},
]
DEFER_EVENTS = [
    {"id": "b9a91769d141435ca6e38652d21becae", "child": "8280a8970039464794343983594aff85",
     "type": "dispatch_deferred_conversation_busy", "at_ms": 1797010758110},
]
DISPATCHES = [
    {"child": "bed43d150b5d4db895bbc6f3ef114e8e", "status": "completed"},
    {"child": "8280a8970039464794343983594aff85", "status": "completed"},
]
WINDOWS = {
    "AMOS-OPS-20261212-af986097": [
        ("user_message", None, 1797010750450), ("status_update", "running", 1797010751296),
        ("assistant_message", None, 1797010757433), ("status_update", "stopped", 1797010758970)],
    "AMOS-OPS-20261212-69584f47": [
        ("user_message", None, 1797010824532), ("status_update", "running", 1797010825402),
        ("assistant_message", None, 1797010831714), ("status_update", "stopped", 1797010833308)],
}

def check(turns, defer_events, dispatches, windows):
    problems = []
    # per-item deferred pairing: same child, |dt|<=5000ms, each event used once
    used = set()
    for t in [x for x in turns if x["status"] == "deferred"]:
        if t["detail"].get("reason") != "conversation_busy":
            problems.append(f"deferred {t['id']} detail reason != conversation_busy")
        if "request_id" in t["detail"]:
            problems.append(f"deferred {t['id']} carries request_id (execution attempt?)")
        cands = [e for e in defer_events if e["child"] == t["child"]
                 and abs(e["at_ms"] - t["submitted_ms"]) <= 5000 and e["id"] not in used]
        if len(cands) != 1:
            problems.append(f"deferred {t['id']} pairing candidates={len(cands)}")
        else:
            used.add(cands[0]["id"])
    if len(used) != len(defer_events):
        problems.append("unpaired defer events remain")
    # dispatch uniqueness per child
    from collections import Counter
    dc = Counter(d["child"] for d in dispatches if d["status"] == "completed")
    if any(v != 1 for v in dc.values()) or len(dc) != 2:
        problems.append(f"dispatch completed per child {dict(dc)}")
    # delivered exactly one per child, with request_id
    for child in dc:
        dl = [t for t in turns if t["child"] == child and t["status"] == "delivered"]
        if len(dl) != 1 or "request_id" not in dl[0]["detail"]:
            problems.append(f"child {child} delivered turns {len(dl)}")
    # provider windows: sequence user<running<assistant<stopped, stopped latest
    for ticket, w in windows.items():
        types = [(a, b) for a, b, _ in w]
        if types != [("user_message", None), ("status_update", "running"),
                     ("assistant_message", None), ("status_update", "stopped")]:
            problems.append(f"{ticket} window sequence {types}")
        ts = [c for _, _, c in w]
        if ts != sorted(ts) or len(set(ts)) != len(ts):
            problems.append(f"{ticket} window timestamps not strictly increasing")
    return problems

if __name__ == "__main__":
    base = check(TURNS, DEFER_EVENTS, DISPATCHES, WINDOWS)
    print("wave1 problems:", base)
    assert base == []
    # negative controls
    t2 = copy.deepcopy(TURNS); t2[1]["child"] = "bed43d150b5d4db895bbc6f3ef114e8e"  # mismatched child, count equal
    assert check(t2, DEFER_EVENTS, DISPATCHES, WINDOWS), "mismatched pairing must fail"
    d2 = DISPATCHES + [dict(DISPATCHES[0])]  # duplicate dispatch
    assert check(TURNS, DEFER_EVENTS, d2, WINDOWS), "duplicate dispatch must fail"
    w2 = copy.deepcopy(WINDOWS); w2["AMOS-OPS-20261212-af986097"] = w2["AMOS-OPS-20261212-af986097"][:3]  # missing stopped
    assert check(TURNS, DEFER_EVENTS, DISPATCHES, w2), "missing stopped must fail"
    w3 = copy.deepcopy(WINDOWS)
    w3["AMOS-OPS-20261212-af986097"][3] = ("status_update", "stopped", 1797010751000)  # stale stopped before assistant
    assert check(TURNS, DEFER_EVENTS, DISPATCHES, w3), "stale stopped must fail"
    t3 = copy.deepcopy(TURNS); t3[1]["detail"]["request_id"] = "x"  # deferred with execution id
    assert check(t3, DEFER_EVENTS, DISPATCHES, WINDOWS), "deferred with request_id must fail"
    print("negative controls OK: mismatched-pairing, duplicate-dispatch, missing-stopped, stale-stopped, deferred-request-id all FAIL")
    print(json.dumps({"wave1_pass": True}, ensure_ascii=False))
