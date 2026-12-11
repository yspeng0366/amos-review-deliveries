# Zero-Cost P2 — Cloud Runner Deployment & Real Drills (2026-12-11)

Scope per taskbook P2 (`REVIEWS/ZERO_COST_FORMAL_CHANNEL_TASKBOOK_20261211.md`)
after Rev4 review PASS (`274bf26`, A-3 closed, P0/P1 accepted).
Boundaries held: AMOS production untouched, no Manus key injected, Cue not
connected, zero new cost. E2E acceptance remains the reviewer's call; this
report evidences one real deployed round, not unattended production.

## 1. Identity hardening (Rev4 non-blocking note) — closed

`channel/validate_pointer.py::decide_action` now validates identity field
types before forming the dedup key (task_id/delivery_sha non-empty str,
review_round int 1..999, bool excluded); unhashable values (list/dict/set)
return `SKIP_INVALID_OR_UNPROVEN` instead of raising `TypeError` at
`key in seen_keys`. New `channel/test_validate_pointer_p2.py` (6 tests):
RED on Rev4 validator (20 failed incl. subtests, EXIT=1,
`evidence/zero_cost_p2_red_on_rev4.txt`), green after fix. Merged suite
**143 passed, 52 subtests, EXIT=0** (`evidence/zero_cost_p2_local_tests.txt`).

## 2. Deployment to cloud runner — done, hash-verified

Deployed to `/opt/chatgpt-runner/` on the resident cloud runner (originals
backed up as `*.bak-p2-20261211081852`):

| file | sha256 (repo == deployed) |
|---|---|
| `watcher/runner_state.py` | `64acb487…addd14f` |
| `watcher/send_pointer.py` | `b6b5ea4c…083624e` |
| `watcher/runner_p2.py` | `d654fd2e…287d80e` |
| `watcher/drill_restart.py` | `62f56471…098f4d` |
| `watcher/probe.py` | `66aeac07…abab` |

- `send_pointer.py` is now in-repo (was VPS-only), refactored to report the
  submitted milestone (composer cleared after Enter) via callback;
  unconfirmed submission raises `SubmissionUnconfirmed`. CLI compat kept.
- `runner_p2.py` (new) wires the Rev2–Rev4 ledger to the real send path:
  SerialLock → claim → persist submission_started before click → submitted
  → replied → finish (only from replied); replay/unknown → no UI action;
  heartbeat busy → idle/degraded. One JSON summary per run.
- `probe.py` in-repo; additionally publishes six-state `heartbeat.json`
  (idle/login_required/offline/degraded; never overwrites runner's busy).
  Live check: probe `logged_in`, heartbeat `idle/online`
  (`evidence/zero_cost_p2_deploy_drill.txt`).
- Live ledger: `/opt/chatgpt-runner/runner_state.db`, lock `runner.lock`.

## 3. Real restart drills — pass

- **Process-death recovery** (`watcher/drill_restart.py`, run on the cloud
  runner with deployed code; children SIGKILLed, no mocks): 5/5 pass —
  unsubmitted claim takeover fencing 1→2 after lease expiry;
  submission_started → `SUBMISSION_UNKNOWN`, never reclaimed; done replay
  refused; serial lock refused while holder alive, free after SIGKILL
  (`evidence/zero_cost_p2_deploy_drill.txt`; local run
  `evidence/zero_cost_p2_drill_local.txt`).
- **Resident Chrome restart**: `systemctl restart chatgpt-chrome`
  (MainPID 515035 → 628644), probe returned `logged_in` ~16s later with no
  re-login, heartbeat `idle` (`evidence/zero_cost_p2_chrome_restart.txt`).

## 4. Real pointer closed loop — one full round done

Via deployed `runner_p2.py`, conversation (18), 2026-12-11 08:19:45–08:21:10 UTC:

- task_id `zero-cost-p2-drill-20261211`, delivery_sha
  `274bf266454cbd334dba6fad90531524a78167b5`, review_round 1,
  run_id `run-p2-20261211-001`, fencing 1, attempt 1.
- Ledger phases all persisted: claimed_not_submitted 08:19:45 →
  submission_started 08:19:45 → submitted 08:20:45 → replied 08:21:10 →
  done 08:21:10, result_ref `REVIEWS/ZERO_COST_P2_DRILL_VERDICT_20261211.md`
  (`evidence/zero_cost_p2_closed_loop.txt`).
- ChatGPT wrote the receipt and replied commit
  `5a35c42f441a9cdce3fbc9598e247732856d5c76`; Muse pulled and read back the
  file: task_id/delivery_sha/run_id match, `verdict: PASS` (receipt scope
  only, as written in the file). Readback verified = committed step.
- **Replay**: same task re-run immediately → `skipped_no_claim`, ledger
  unchanged (still run-001/done), no UI send
  (`evidence/zero_cost_p2_replay.txt`). Heartbeat back to `idle`.

## 5. Remaining / honest limits

- One supervised round + drills; long-run unattended operation, network-loss
  mid-send, and login-expiry recovery are not yet evidenced.
- C-2 CI workflow patch still BLOCKED (token scope), unchanged.
- Cue injection and production wiring remain separate user gates.
- Zero-cost check: no paid API/plan/hosting added; existing runner only.
