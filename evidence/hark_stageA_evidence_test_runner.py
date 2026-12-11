#!/usr/bin/env python3
"""Deterministic fixture runner: builds positive + negative records
from the committed sample and runs the validator on each.
Usage: python3 evidence/hark_stageA_evidence_test_runner.py
Exit 0 iff every case matches its expected exit code."""
import copy, json, subprocess, sys, tempfile, os, platform
import importlib.metadata as md

base = json.load(open("evidence/hark_stageA_evidence_sample.json"))
ROOT = "evidence/sample_artifacts"
SCHEMA = "evidence/hark_stageA_evidence_schema.json"

def run(rec):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(rec, f); path = f.name
    p = subprocess.run(["python3", "evidence/hark_stageA_evidence_validator.py",
                        path, SCHEMA, ROOT], capture_output=True, text=True)
    os.unlink(path)
    return p.returncode, (p.stdout + p.stderr).strip()

cases = [("positive_sample", base, 0)]
def neg(name, fn):
    c = copy.deepcopy(base); fn(c); cases.append((name, c, 1))
neg("neg_reply_mismatch", lambda c: c.update(reply_text="ffffffffffff"))
neg("neg_over_180s", lambda c: c.update(reply_at="2026-12-12T04:04:00+08:00"))
neg("neg_no_reply_seen", lambda c: c.update(poll_timeline=[
    {"at": "2026-12-12T04:00:35+08:00", "result": "no_reply"},
    {"at": "2026-12-12T04:00:50+08:00", "result": "no_reply"}]))
neg("neg_missing_screenshot", lambda c: c["screenshots"][1].update(file="nope.png"))
neg("neg_path_traversal", lambda c: c["screenshots"][1].update(file="../hark_stageA_evidence_sample.json"))
neg("neg_hash_mismatch", lambda c: c["screenshots"][1].update(sha256="a" * 64))
neg("neg_unknown_nested_baseline", lambda c: c["baseline"].update(extra=1))
neg("neg_unknown_nested_identity", lambda c: c["identity_check"].update(extra=1))
neg("neg_unknown_nested_poll", lambda c: c["poll_timeline"][0].update(extra=1))
neg("neg_unknown_nested_screenshot", lambda c: c["screenshots"][0].update(extra=1))
neg("neg_poll_interval", lambda c: c.update(poll_timeline=[
    {"at": "2026-12-12T04:00:55+08:00", "result": "reply_seen"}]))
neg("neg_poll_after_reply", lambda c: c["poll_timeline"].append(
    {"at": "2026-12-12T04:01:05+08:00", "result": "no_reply"}))
neg("neg_reply_seen_time_mismatch", lambda c: c.update(poll_timeline=[
    {"at": "2026-12-12T04:00:35+08:00", "result": "reply_seen"}]))
neg("neg_baseline_after_submit", lambda c: c["baseline"].update(
    checked_at="2026-12-12T04:00:30+08:00"))
neg("neg_succeeded_unknown_submit", lambda c: c.update(submit_state="unknown"))
neg("neg_duplicate_role", lambda c: c["screenshots"][2].update(role="submit"))
neg("neg_baseline_metadata_mismatch", lambda c: c["baseline"].update(sha256="f" * 64))
neg("neg_identity_after_submit", lambda c: c["identity_check"].update(
    checked_at="2026-12-12T04:00:30+08:00"))
neg("neg_missing_field", lambda c: c.pop("marker"))
neg("neg_naive_timestamp", lambda c: c.update(submitted_at="2026-12-12T04:00:20"))

def main():
    print(f"python: {platform.python_version()}  jsonschema: {md.version('jsonschema')}")
    print("validator command: python3 evidence/hark_stageA_evidence_validator.py <record.json> "
          "evidence/hark_stageA_evidence_schema.json evidence/sample_artifacts")
    bad = 0
    for name, rec, want in cases:
        code, out = run(rec)
        ok = code == want
        bad += 0 if ok else 1
        print(f"{name}: exit={code} expected={want} {'OK' if ok else 'MISMATCH'} -> {out}")
    print(f"aggregate: {len(cases)-bad}/{len(cases)} as expected")
    return 0 if bad == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
