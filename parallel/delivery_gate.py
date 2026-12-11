#!/usr/bin/env python3
"""AMOS delivery gate: run BEFORE sending a review pointer to ChatGPT.

Usage:
  python3 parallel/delivery_gate.py \
    --report parallel/LANE_X_REPORT.md \
    --manifest evidence/MANIFEST_LANE_X.sha256 \
    --evidence evidence/lane_x_tests.txt \
    [--source impl-snapshot/app/foo.py ...] \
    [--test impl-snapshot/tests/test_foo.py ...] \
    [--impl-sha <40hex>] [--check-remote]

Exit 0 = gate PASS (pointer may be sent). Exit 1 = FAIL, fix and re-run.
Checks: report exists & names impl SHA + honest status; manifest entries
exist and sha256 match; evidence has raw pytest output (passed/failed);
source/test files present in delivery repo (not only .pyc); no secret-like
strings; optional: local HEAD == origin/master (ls-remote readback).
"""
import argparse, hashlib, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
fails = []

def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  {detail}" if detail else ""))
    if not ok:
        fails.append(name)

def sha256(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--evidence", action="append", default=[])
    ap.add_argument("--source", action="append", default=[])
    ap.add_argument("--test", action="append", default=[])
    ap.add_argument("--impl-sha", default="")
    ap.add_argument("--check-remote", action="store_true")
    a = ap.parse_args()

    rep = ROOT / a.report
    check("report exists", rep.is_file(), a.report)
    text = rep.read_text(errors="replace") if rep.is_file() else ""
    check("report names impl SHA", bool(re.search(r"\b[0-9a-f]{40}\b", text)) or bool(a.impl_sha),
          "40-hex SHA in report or --impl-sha")
    if a.impl_sha:
        check("impl SHA in report", a.impl_sha[:7] in text, a.impl_sha[:7])
    check("honest status stated", any(k in text for k in ("BLOCKED", "PARTIAL", "PASS", "未改生产", "非生产")),
          "BLOCKED/PARTIAL/non-prod must be explicit, never hidden")

    man = ROOT / a.manifest
    check("manifest exists", man.is_file(), a.manifest)
    entries = 0
    if man.is_file():
        for line in man.read_text(errors="replace").splitlines():
            m = re.match(r"^([0-9a-f]{64})\s+\*?(.+)$", line.strip())
            if not m: continue
            entries += 1
            p = ROOT / m.group(2).strip()
            # manifest paths may be impl-repo relative; try snapshot mirror
            if not p.is_file():
                alt = ROOT / "impl-snapshot" / m.group(2).strip()
                p = alt if alt.is_file() else p
            check(f"manifest file {m.group(2).strip()}", p.is_file() and sha256(p) == m.group(1))
    check("manifest non-empty", entries > 0, f"{entries} entries")

    check("evidence provided", len(a.evidence) > 0, "raw test output required")
    for ev in a.evidence:
        p = ROOT / ev
        ok = p.is_file() and bool(re.search(r"\d+ (passed|failed|skipped)", p.read_text(errors="replace")))
        check(f"evidence raw output {ev}", ok)
    for kind, files in (("source", a.source), ("test", a.test)):
        check(f"{kind} files declared", len(files) > 0, "packaging omission = REVISE (Lane A/C/D lesson)")
        for f in files:
            p = ROOT / f
            check(f"{kind} in delivery repo {f}", p.is_file() and p.suffix != ".pyc" and p.stat().st_size > 0)

    scanned = [rep, man] + [ROOT / x for x in a.evidence + a.source + a.test]
    bad = [str(p) for p in scanned if p.is_file() and SECRET_RE.search(p.read_text(errors="replace"))]
    check("no secret-like strings", not bad, ",".join(bad))

    if a.check_remote:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        remote = subprocess.run(["git", "ls-remote", "origin", "refs/heads/master"], cwd=ROOT, capture_output=True, text=True).stdout.split()
        check("SHA readback HEAD==origin/master", bool(remote) and head == remote[0], head[:7])

    print("\nGATE:", "PASS - pointer may be sent" if not fails else f"FAIL ({len(fails)}): {fails}")
    sys.exit(0 if not fails else 1)

if __name__ == "__main__":
    main()
