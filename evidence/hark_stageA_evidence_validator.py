#!/usr/bin/env python3
"""Cross-field validator for Hark Stage A evidence records.
Enforces what JSON Schema alone cannot: 180s deadline, <=15s poll
interval, reply==marker, chronology, succeeded requires visible
submit, exactly one screenshot per role, baseline hash consistency."""
import json, sys
from datetime import datetime

def validate(s):
    errs = []
    t = lambda x: datetime.fromisoformat(x)
    if s.get("reply_text") != s.get("marker"):
        errs.append("reply_text != marker")
    if not (t(s["marker_generated_at"]) < t(s["submitted_at"]) < t(s["reply_at"])):
        errs.append("chronology violated")
    if (t(s["reply_at"]) - t(s["submitted_at"])).total_seconds() > 180:
        errs.append("reply after 180s deadline")
    polls = [t(p["at"]) for p in s["poll_timeline"]]
    if len(polls) > 12:
        errs.append("poll count > 12")
    prev = t(s["submitted_at"])
    for at in polls:
        if (at - prev).total_seconds() > 15 or at <= prev:
            errs.append("poll interval not in (0,15]s")
            break
        prev = at
    if s["verdict"] == "succeeded" and s["submit_state"] != "visible_in_thread":
        errs.append("succeeded with submit_state != visible_in_thread")
    roles = [x["role"] for x in s["screenshots"]]
    if sorted(roles) != ["baseline", "end", "submit"]:
        errs.append("screenshots must be exactly one baseline/submit/end")
    base = [x for x in s["screenshots"] if x["role"] == "baseline"]
    if base and (base[0]["sha256"] != s["baseline"]["sha256"]
                 or base[0]["file"] != s["baseline"]["screenshot"]):
        errs.append("baseline screenshot/hash mismatch")
    if s["baseline"].get("marker_absent") is not True:
        errs.append("baseline marker_absent != true")
    return errs

if __name__ == "__main__":
    rec = json.load(open(sys.argv[1]))
    errs = validate(rec)
    print("PASS" if not errs else "FAIL: " + "; ".join(errs))
    sys.exit(0 if not errs else 1)
