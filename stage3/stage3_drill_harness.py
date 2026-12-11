#!/usr/bin/env python3
"""Stage 3 fault-drill harness: run each drill class and emit a
run-bound JSON record (expected / actual / side-effect semantics).

Usage: python3 stage3/stage3_drill_harness.py [--run-id ID] [--out PATH]
Exit 0 iff every drill passes. Offline, deterministic, zero cost.
"""
import argparse
import io
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "watcher" / "tests"))
sys.path.insert(0, str(ROOT / "watcher"))
sys.path.insert(0, str(ROOT / "channel"))

import test_stage3_drills as drills  # noqa: E402

DRILLS = [
    ("1_runner_restart", drills.Drill1RunnerRestart,
     "restart never re-dispatches; crash mid-dispatch recovers with "
     "same run_id (idempotent) or parks needs_manual (non-idempotent)"),
    ("2_network_outage", drills.Drill2NetworkOutage,
     "offline polls dispatch/lose nothing; recovery dispatches once; "
     "pointer advanced during outage is not re-submitted"),
    ("3_old_pointer_replay", drills.Drill3OldPointerReplay,
     "older review_round after newer claimed = SKIP_REPLAY, no dispatch"),
    ("4_duplicate_delivery", drills.Drill4DuplicateDelivery,
     "same-batch duplicates and repeated polls dispatch exactly once"),
    ("5_readback_timeout", drills.Drill5ReadbackTimeout,
     "real TimeoutError/TimeoutExpired -> pending_retry/NOT ACCEPTED, "
     "never inferred success, never a commit"),
    ("6_malformed_receipt", drills.Drill6MalformedReceipt,
     "syntax-damaged receipt = terminal result_mismatch, no commit"),
    ("7_commit_interruption", drills.Drill7CommitInterruption,
     "committer crash = commit_error retryable; retry commits exactly "
     "once with exact identity; restart does not double-commit"),
]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default="stage3-drill-local")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    records, all_ok = [], True
    for name, cls, expected in DRILLS:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(cls)
        stream = io.StringIO()
        result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
        ok = result.wasSuccessful()
        all_ok = all_ok and ok
        records.append({
            "drill": name, "expected": expected,
            "actual": "PASS" if ok else "FAIL",
            "tests_run": result.testsRun,
            "failures": len(result.failures), "errors": len(result.errors),
            "side_effects": "asserted in-test (dispatch/commit counts)",
        })
        print(f"{name}: {'PASS' if ok else 'FAIL'} "
              f"({result.testsRun} tests)")
    record = {
        "run_id": args.run_id,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scope": "offline deterministic drills; non-production; "
                 "no network, no credentials, no production writes",
        "drills": records,
        "verdict": "PASS" if all_ok else "FAIL",
    }
    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
