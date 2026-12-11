# Zero-Cost E2E — Automatic Discovery, Readback, Network-Loss Drill (2026-12-11)

Scope: close the three formal-E2E gaps named in the P2 review
(`REVIEWS/ZERO_COST_P2_REVIEW_20261211.md`, verdict PASS limited /
E2E NOT ACCEPTED): (1) resident watcher automatic pointer discovery,
(2) automatic Muse readback/consumption, (3) short network-loss
recovery. Boundaries held: AMOS production untouched, no Manus key
injected, Cue not connected, zero new cost (existing cloud runner +
local machine only; `git` apt package installed on the runner, $0).

## 1. Integration (commit `3bf6bac`, allowlist fix `d364176`)

Three scratch lanes integrated into `watcher/`:

- `watcher_auto.py` — resident discovery: polls `chatgpt-inbox/*.json`
  (git-protocol source, pinned to fetched head SHA; GitHub REST source
  kept), authoritative `channel/validate_pointer.py::decide_action`
  (deployed copy alongside; missing validator = fail-closed SKIP,
  never the simplified default), discovery ledger before dispatch,
  runner dispatch builds the two-commit reply-protocol pointer text
  and calls `runner_p2.py` argv-only.
- `readback_auto.py` — Muse readback poller: pointer source changed
  from a `pointers.json` document to `chatgpt-inbox/` enumeration
  (REST and git sources); verifies review commit ancestry, result
  file at that exact SHA, header identity, verdict enum; only then
  invokes the committer.
- `commit_pointer.py` — idempotent committer: re-fetches origin,
  checks six identity fields, `replied -> committed` single-file
  commit, already-committed = no-op, push race re-verify ≤3.
- `milestone_guard.py` wired into `runner_p2.py`
  (submitted/replied/finish; failed milestone write aborts, heartbeat
  degraded, no done report) — closes the P2 review hardening note.
- `drill_network_sim.py` — 4 simulated outage scenarios, all
  assertions pass.
- Found live during drill setup: `artifact_refs` allowlist lacked
  `watcher/`; drill pointer was rejected `PATH_NOT_ALLOWED`. Fixed in
  validator + protocol doc + regression test (`d364176`).
- Git-protocol sources added because unauthenticated GitHub REST is
  60 req/h/IP and 30–60 s polling would rate-limit; `git fetch` has
  no such quota. No tokens anywhere in the loop.

Suite after integration: **240 passed, 1 skipped, 82 subtests**
(watcher/tests + channel). After Rev2 fixes (below):
**266 passed, 1 skipped, 107 subtests**.

## 2. Deployment

- Cloud runner `/opt/chatgpt-runner/`: `watcher_auto.py`,
  `milestone_guard.py`, `runner_p2.py` (guarded), `validate_pointer.py`
  deployed sha256-identical to repo; systemd unit
  `chatgpt-watcher-auto.service` enabled, `--loop --interval 30`,
  git source (bare clone `deliveries.git`), runner dispatch to the
  resident logged-in conversation. First poll failed offline (no
  `git` binary on host); after apt install, poll online,
  `last_head=3bf6bac…`, `discovered_total=0`.
- Local machine: `readback_auto.py --loop --interval 30` with git
  source over a dedicated clone and `commit_pointer.py` committer;
  status `ok`, dry_run=false. (Local poller is a background process,
  not a system service — this VM has no user systemd/crontab; it
  needs restart after VM replacement. Honest limit.)

## 3. Real drill r1 — full loop with network interruption

Task `zero-cost-e2e-drill-20261211`, delivery_sha `d364176…`,
run `run-zero-cost-e2e-drill-20261211-r1-1`. Timeline (UTC):

| time | event |
|---|---|
| 08:44:04 | Runner egress to GitHub blocked only (`iptables OUTPUT DROP 140.82.112.0/20`); `git ls-remote` times out (exit 124); ChatGPT probe still `logged_in` (UI egress untouched) |
| 08:44:19 | Pointer committed+pushed `61fd72d` (status=pending, validator ok, action EXECUTE) while blocked |
| 08:45:49 | Watcher poll `state=offline`, `discovered_total=0`, discovery ledger empty — nothing lost, nothing dispatched |
| 08:46:11 | Block removed; `git ls-remote` restored (head `61fd72d`) |
| ~08:46:4x | Watcher auto-discovers pointer, dispatches runner once; heartbeat busy with task |
| 08:48:04 | ChatGPT result commit `dac96a1` `review(...): r1 REVISE ...` |
| 08:48:19 | ChatGPT pointer commit `20c89c1` status=replied, result_ref + review_commit_sha=dac96a1, submission ui_confirmed |
| 08:48:49 | Runner ledger `state=done phase=done attempt=1 fencing=1`; watcher dispatch outcome returncode 0 |
| 08:48:55 | Readback poller auto-commits pointer `169ea07` status=committed (examined 1, committed 1, mismatch 0) |

Exactly one UI submission (single run_id, attempt=1, fencing=1);
same pointer never re-dispatched on subsequent polls
(`discovered_total` stayed 1). The verdict was REVISE (below) — the
loop mechanics are what this drill evidences; acceptance remains the
reviewer's call.

## 4. r1 verdict REVISE (F1–F4) and Rev2 fixes

GPT source review at `dac96a1` found: F1 discovery-ledger crash
window can permanently strand a task; F2 watcher used the selector
without full pointer validation; F3 readback could commit without
UI-submission proof; F4 dispatch outcomes not classified/acted on.

Rev2 fixes (this delivery):

- F1/F4: discovery ledger is a recoverable outbox — `dispatching` /
  dispatch-error / nonzero-or-timeout runner outcomes are re-dispatched
  next poll with the **same run_id** (runner ledger dedups UI
  submission), capped at 5 re-dispatches then `terminal_failed` +
  status `degraded`; returncode 0 is terminal. Crash-injection and
  legacy-DB migration tests added.
- F2: full authoritative `validate_pointer()` before selector and
  dispatch; validator absence/error = skip. Tests: short SHA,
  missing/extra fields, bad refs, bad timestamps, credential-shaped
  content (value never written to ledger).
- F3: readback enforces submission proof (phase/attempt_id/kind/at/
  detail) + full validation before committer; proof failure =
  terminal `result_mismatch`, validator-load failure =
  `pending_retry` (never commit). `commit_pointer.py` independently
  validates old pointer + transition, validator missing = fail-closed
  exit. 17 negative variants covered.

## 5. Remaining / honest limits

- One real drill round (r1) + Rev2 code fixes; r2 live round and
  formal E2E acceptance are the reviewer's next call.
- Local readback poller is a background process (restart after VM
  replacement); cloud watcher is systemd-resident.
- Conversation (18) hit the context-window-full banner during r1
  reply capture; next round may need the new-chat continuation.
- Login-expiry recovery and long-run unattended operation still
  unevidenced. C-2 CI workflow patch still BLOCKED (token scope).
- Cue injection and production wiring remain separate user gates.
