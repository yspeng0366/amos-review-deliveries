# Zero-Cost E2E Report

## Revision 1 (summary)

Resident watcher auto-discovery, automatic readback/commit, and network
disconnect simulation were integrated (3bf6bac, suite 240 passed) and a real
drill pointer was dispatched through the cloud runner, reviewed, and committed
(r1 verdict REVISE, dac96a1; pointer committed 169ea07). Formal E2E was NOT
ACCEPTED: findings F1-F4 below.

## Revision 2 — closing F1-F4 (drill r1 verdict REVISE)

Verdict: `REVIEWS/zero-cost-e2e-drill-20261211-r1-run-zero-cost-e2e-drill-20261211-r1-1.md`
(dac96a1). Two parallel lanes, merged: lane A `bc32415` (F1/F2/F4),
lane B `ca16556` (F3).

### F1 (P1) — dispatch crash recovery / recoverable outbox

`watcher/watcher_auto.py`: discovery ledger is now a state machine
`queued -> dispatching -> done/runner_claimed/retryable/needs_manual`
(legacy rows migrated; legacy `dispatching` becomes recoverable). A new
pointer is first recorded `queued` with its immutable run_id and pointer
JSON; a crash therefore leaves a recoverable row, never a permanently
consumed key. Each poll reconciles recoverable rows: re-validate the
current pointer in full; still pending -> re-dispatch the same key/run_id;
no longer pending -> `runner_claimed` (superseded); now invalid ->
`needs_manual`. Uncertain outcomes (crash mid-dispatch, timeout, exception)
are re-dispatched only when the dispatch target is idempotent
(`--runner-path`, runner persistent ledger refuses duplicate UI submission,
claimed -> safe-duplicate); non-idempotent targets go to `needs_manual`
instead of blind resend. Proven pre-claim failures (spawn failure,
lock_held, failed_pre_send) are retryable in both modes, attempts capped
at 10 (lock_held exempt) before manual handling.

Crash-injection tests: death immediately after discovery commit, queued
row recovery, spawn failure, exception idempotent/non-idempotent, timeout
before/after runner claim, legacy row migration, pointer claimed/invalid
at recovery time.

### F2 (P1) — full pointer validation before dispatch

Every fetched pointer now runs the authoritative
`channel/validate_pointer.py::validate_pointer()` (including raw-size:
git/GitHub sources return `(path, pointer, raw_bytes)`; canonical JSON
byte count fallback) before `decide_action()` and before dispatch. The
loader requires both `validate_pointer` and `decide_action`. Validator
absence, import failure, exception, or any validation error is a
skip/error, never permission to execute, and does not consume the key
(no ledger row), so a fixed pointer or restored validator can still
execute the same key. An injected decide function cannot waive validation.

Negative tests: short/non-hex delivery SHA, missing/extra fields, invalid
artifact refs, malformed timestamps, credential-shaped field and value,
oversized raw, validator missing, validator import failure, same key
executes after the pointer is fixed.

### F3 (P1) — submission-proof gate before readback/commit

`watcher/readback_auto.py` and `watcher/commit_pointer.py` both force-load
the authoritative v1.1 validator; load failure, missing function,
exception, or non-list result all fail closed. The optional
transition-validator bypass in commit_pointer is removed.

Readback validates the complete old pointer (serialized raw_bytes size,
clock-skew window) plus explicit binding before any network read or
committer call: `schema_version=="1.1"`, legal status, attempt integer
1..5 (non-bool), `submission.phase=="submitted"`,
`submission.attempt_id==run_id`, `submission.evidence.kind=="ui_confirmed"`,
evidence timestamp valid RFC3339 UTC, detail non-empty after strip and
<=500 chars. Invalid pointer -> terminal `result_mismatch`
(`pointer_invalid:...`), committer never invoked. Validator unavailable ->
`pending_retry` (recoverable), never committed.

Committer loads the validator before touching the repo, independently
validates the old pointer from origin raw bytes on every fetch round,
requires full validation even to confirm `already` (a proof-less committed
pointer is not endorsed), and validates the exact serialized proposed
committed pointer plus `validate_transition` before checkout/commit/push.

Negative tests: 46 sub-cases (submission missing/null/malformed/extra key,
evidence missing, phase started/not_started, wrong run, wrong kind, bad
timestamps incl. offset/garbage/impossible date, detail empty/blank/
overlong, attempt 0/6/bool, schema 1.0, unknown field, short SHA, invalid
artifact ref, malformed last_error, proof-less already, validator load
failure on both sides) — committer never invoked, pointer never committed.

### F4 (P2) — dispatch outcome classification

`classify_dispatch_result()`: done -> `done`; skipped_no_claim ->
`safe_duplicate/runner_claimed`; lock_held/failed_pre_send/spawn_failed ->
`retryable` (owner=watcher); milestone_write_failed/submission_unknown/
failed -> `needs_manual` (owner=operator, UI may have started, never
resent); timeout/exception/unparseable exit -> uncertain (retry only if
idempotent, else manual). `make_runner_dispatch` parses the runner JSON
result and classifies spawn failure instead of raising. Status and poll
summary expose `degraded`/`health`/`failures[]` (classification,
recovery_owner, attempts, last_error), `recoverable_total`, and per-entry
classification/state/retryable/recovery_owner/ui_may_have_started.

Tests for every runner exit/result class plus watcher integration.

### Test evidence

- Lane A new tests: 30 in `watcher/tests/test_watcher_auto_rev2.py`; on old
  code only the valid-pointer control passes
  (FAILED failures=9, errors=26 incl. subTests) —
  `evidence/ZERO_COST_E2E_REV2_LANE_A_RED_ON_OLD.txt`; new code 30/30 OK.
- Lane B new tests: `TestSubmissionProofGate` 6 tests / 46 sub-cases; old
  code 46/46 red — `evidence/ZERO_COST_E2E_REV2_LANE_B_RED_ON_OLD.txt`;
  new code 6/6 green. The real r1 drill pointer passes the new gate.
- Merged full suites: watcher unittest discover **188 tests OK**
  (`evidence/ZERO_COST_E2E_REV2_WATCHER_TESTS.txt`); channel unittest
  discover 47 tests OK; pytest channel/tests + watcher/tests
  **230 passed, 79 subtests passed** (`evidence/ZERO_COST_E2E_REV2_PYTEST.txt`).

### Deployment and re-drill observations

- Rev2 `watcher_auto.py` deployed to the cloud runner
  (`/opt/chatgpt-runner/watcher_auto.py`, sha256
  118c9a1ae26a49ca40a8498e8181cc4d332a2b1eef01af6ee1d16364da5594da,
  identical in repo and deployed; previous version backed up
  `watcher_auto.py.bak-rev2-*`); `validate_pointer.py` already deployed
  with matching sha256. Service restarted, active.
- First Rev2 poll: `health: ok`, `degraded: false`, `failures: []`,
  `dispatch_idempotent: true`. A fresh r2 drill pointer present in the
  inbox was reconciled as `classification: safe_duplicate` (runner had
  already claimed it) — no duplicate UI submission, outcome classified
  and recorded instead of silently consumed (F1/F4 behaviour live).
- Formal E2E acceptance remains the reviewer's call on the r2 drill
  evidence bundle; this report does not claim it.

### Boundaries

AMOS production untouched, no Manus Key injected, Cue not connected,
zero added cost.

## 合并注记（2026-12-11）
master 曾并行落入另一 Rev2 实现（adf8f3b，suite 266）；本次合并以分支 agent/zc-e2e-rev2-merge（b7f7b6a，已部署云电脑 runner，watcher_auto 哈希一致）为准，watcher 三文件+测试+本报告取分支版，adf8f3b 实现被取代。r2 指针 delivery_sha 以合并提交为准。
