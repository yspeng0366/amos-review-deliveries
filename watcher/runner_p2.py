#!/usr/bin/env python3
"""Zero-cost P2 runner: one pointer task through the resident UI with
the persistent ledger recording every phase (claim -> submission_started
-> submitted -> replied -> done). Deployed on the cloud runner at
/opt/chatgpt-runner/ alongside runner_state.py and send_pointer.py.

Guarantees (Rev2-Rev4 state layer, now wired to the real send path):
- SerialLock: a second concurrent runner refuses instead of double-send.
- claim() None (replay / live claim / unknown history) -> no UI action.
- mark_submission_started() persists BEFORE the send click; if it
  fails, nothing is sent.
- Unconfirmed submission -> SUBMISSION_UNKNOWN, never auto-resend.
- Success finish only from replied; heartbeat busy -> idle/degraded.

Prints one JSON summary line (timestamps, phases, fencing, reply tail).
Exit 0 = done or cleanly skipped (duplicate); 3 = lock held; 1 = failed.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runner_state import SerialLock, TaskLedger, write_heartbeat  # noqa: E402
from send_pointer import SubmissionUnconfirmed, send_and_wait  # noqa: E402

BASE = "/opt/chatgpt-runner"


def _ts():
    return datetime.now(timezone.utc).isoformat()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-id", required=True)
    ap.add_argument("--delivery-sha", required=True)
    ap.add_argument("--review-round", type=int, default=1)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--result-ref", default=None)
    ap.add_argument("--db", default=f"{BASE}/runner_state.db")
    ap.add_argument("--lock", default=f"{BASE}/runner.lock")
    ap.add_argument("--heartbeat", default=f"{BASE}/heartbeat.json")
    ap.add_argument("--lease-seconds", type=int, default=1800)
    args = ap.parse_args(argv)
    key = (args.task_id, args.delivery_sha, args.review_round)
    out = {"task_id": args.task_id, "delivery_sha": args.delivery_sha,
           "review_round": args.review_round, "run_id": args.run_id,
           "started_at": _ts(), "phases": []}

    lock = SerialLock(args.lock)
    if not lock.acquire():
        out.update(result="lock_held", finished_at=_ts())
        print(json.dumps(out, ensure_ascii=False))
        return 3
    ledger = TaskLedger(args.db)
    try:
        fencing = ledger.claim(*key, args.run_id,
                               lease_seconds=args.lease_seconds)
        if fencing is None:
            out.update(result="skipped_no_claim",
                       ledger=ledger.status(*key), finished_at=_ts())
            print(json.dumps(out, ensure_ascii=False))
            return 0
        out["fencing"] = fencing
        out["phases"].append({"phase": "claimed_not_submitted",
                              "at": _ts()})
        write_heartbeat(args.heartbeat, "busy",
                        detail="pointer submission in progress",
                        current_task=args.task_id)
        if not ledger.mark_submission_started(*key, fencing):
            ledger.finish(*key, fencing, error="lease lost pre-send",
                          error_code="INTERNAL")
            out.update(result="failed_pre_send",
                       ledger=ledger.status(*key), finished_at=_ts())
            print(json.dumps(out, ensure_ascii=False))
            return 1
        out["phases"].append({"phase": "submission_started", "at": _ts()})

        def on_submitted():
            ok = ledger.mark_submitted(*key, fencing)
            out["phases"].append({"phase": "submitted", "at": _ts(),
                                  "ledger_write": ok})

        try:
            reply = send_and_wait(args.url, args.text,
                                  on_submitted=on_submitted)
        except SubmissionUnconfirmed as exc:
            ledger.mark_submission_unknown(*key, fencing, error=str(exc))
            write_heartbeat(args.heartbeat, "degraded",
                            detail="submission unknown; manual check")
            out.update(result="submission_unknown", error=str(exc),
                       ledger=ledger.status(*key), finished_at=_ts())
            print(json.dumps(out, ensure_ascii=False))
            return 1
        except Exception as exc:  # UI timeout / structure / CDP failure
            # finish() coerces by phase: started -> SUBMISSION_UNKNOWN,
            # submitted -> failed non-retryable, never auto-resent.
            ledger.finish(*key, fencing, error=f"{type(exc).__name__}: {exc}",
                          error_code="UI_TIMEOUT")
            write_heartbeat(args.heartbeat, "degraded",
                            detail=f"send failed: {type(exc).__name__}")
            out.update(result="failed", error=str(exc)[:500],
                       ledger=ledger.status(*key), finished_at=_ts())
            print(json.dumps(out, ensure_ascii=False))
            return 1
        replied = ledger.mark_replied(*key, fencing)
        out["phases"].append({"phase": "replied", "at": _ts(),
                              "ledger_write": replied})
        done = ledger.finish(*key, fencing, result_ref=args.result_ref)
        out["phases"].append({"phase": "done", "at": _ts(),
                              "ledger_write": done})
        write_heartbeat(args.heartbeat, "idle",
                        detail="last pointer round done")
        out.update(result="done" if done else "finish_refused",
                   reply_tail=reply[-2000:],
                   ledger=ledger.status(*key), finished_at=_ts())
        print(json.dumps(out, ensure_ascii=False))
        return 0 if done else 1
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
