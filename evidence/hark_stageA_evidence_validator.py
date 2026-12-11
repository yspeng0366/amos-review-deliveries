#!/usr/bin/env python3
"""Single-entrypoint validator for Hark Stage A evidence records.
Usage: hark_stageA_evidence_validator.py <record.json> [schema.json] [artifact_root]
Runs JSON Schema validation (with format checker) first, then
cross-field rules. Fails closed: any malformed shape/type or
exception yields controlled FAIL with nonzero exit."""
import hashlib, json, sys
from pathlib import Path
from datetime import datetime

def parse_ts(x, errs, field):
    try:
        dt = datetime.fromisoformat(x)
    except Exception:
        errs.append(f"{field} not ISO8601"); return None
    if dt.tzinfo is None:
        errs.append(f"{field} timezone-naive"); return None
    return dt

def check_artifacts(s, root):
    errs = []
    root = Path(root).resolve()
    for x in s["screenshots"]:
        f = (root / x["file"]).resolve()
        if root not in f.parents and f != root:
            errs.append(f"screenshot path escapes artifact root: {x['file']}"); continue
        if not f.is_file():
            errs.append(f"screenshot file missing: {x['file']}"); continue
        digest = hashlib.sha256(f.read_bytes()).hexdigest()
        if digest != x["sha256"]:
            errs.append(f"screenshot hash mismatch: {x['file']}")
    return errs

def validate(s, root="."):
    errs = []
    gen = parse_ts(s["marker_generated_at"], errs, "marker_generated_at")
    base_at = parse_ts(s["baseline"]["checked_at"], errs, "baseline.checked_at")
    id_at = parse_ts(s["identity_check"]["checked_at"], errs, "identity_check.checked_at")
    sub = parse_ts(s["submitted_at"], errs, "submitted_at")
    rep = parse_ts(s["reply_at"], errs, "reply_at")
    if errs: return errs
    if s["reply_text"] != s["marker"]: errs.append("reply_text != marker")
    if not (gen < base_at <= sub and gen < id_at <= sub):
        errs.append("baseline/identity not between marker generation and submission")
    if not (sub < rep): errs.append("reply not after submission")
    if (rep - sub).total_seconds() > 180: errs.append("reply after 180s deadline")
    polls = s["poll_timeline"]
    if len(polls) > 12: errs.append("poll count > 12")
    times = [parse_ts(p["at"], errs, "poll.at") for p in polls]
    if errs: return errs
    prev = sub
    for at in times:
        if not (0 < (at - prev).total_seconds() <= 15):
            errs.append("poll interval not in (0,15]s"); break
        prev = at
    if any(at > rep for at in times): errs.append("poll event after reply_at")
    seen = [p for p in polls if p["result"] == "reply_seen"]
    if not seen: errs.append("no reply_seen poll event")
    elif parse_ts(seen[-1]["at"], [], "x") != rep:
        errs.append("reply_seen poll time != reply_at (observation contract)")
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
    errs += check_artifacts(s, root)
    return errs

def main(argv):
    try:
        rec = json.load(open(argv[1]))
        schema_path = argv[2] if len(argv) > 2 else "evidence/hark_stageA_evidence_schema.json"
        schema = json.load(open(schema_path))
        import jsonschema
        jsonschema.validate(rec, schema, format_checker=jsonschema.FormatChecker())
        errs = validate(rec, argv[3] if len(argv) > 3 else ".")
    except Exception as e:
        print(f"FAIL: {type(e).__name__}: {str(e).splitlines()[0]}")
        return 1
    print("PASS" if not errs else "FAIL: " + "; ".join(errs))
    return 0 if not errs else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv))
