task_id: zero-cost-e2e-drill-20261211
delivery_sha: d36417639ff6ce289407c8115af11f4ed22dfb07
review_round: 1
run_id: run-zero-cost-e2e-drill-20261211-r1-1
verdict: REVISE
next_action: Fix dispatch crash recovery and enforce full pointer/submission validation before dispatch and commit; add focused regression tests.

# Review — Zero-Cost E2E Drill r1

## Scope and basis

Reviewed exactly the requested files at fixed commit `d36417639ff6ce289407c8115af11f4ed22dfb07`:

- `REVIEWS/ZERO_COST_P2_REVIEW_20261211.md`
- `watcher/watcher_auto.py`
- `watcher/readback_auto.py`
- `watcher/commit_pointer.py`
- `watcher/runner_p2.py`

The review also inspected directly referenced validation/guard dependencies to understand the contracts. This was a source review of the fixed commit; no live cloud runner, browser session, network interruption, or test suite was independently operated in this review.

## Verdict

**REVISE — the implementation has the main three-lane shape, but two fail-closed guarantees are incomplete and the dispatch ledger has a task-loss window. Formal E2E is NOT ACCEPTED.**

## Findings

### F1 — P1: watcher can permanently lose a task between ledger insert and dispatch

In `ResidentWatcher.poll_once()`, the watcher commits a `dispatched/dispatching` row to its discovery ledger before invoking `self.dispatch(dispatch_pointer)`. On the next poll, `_already_discovered(key)` causes an unconditional skip. The same permanent skip occurs when dispatch raises or returns a failed/timeout result: the outcome is updated for diagnostics, but the key remains consumed.

There is therefore a crash window after the discovery-ledger commit and before the runner process successfully claims the task. If the watcher dies in that window, no runner-ledger row need exist, yet the watcher will never dispatch that pointer again. A subprocess launch failure or nonzero exit is also not reconciled. This is not merely duplicate protection; it can silently strand valid pending work.

**Required fix:** model discovery as a recoverable outbox/state machine (for example, queued → dispatching → runner_claimed/terminal). On restart, reconcile uncertain dispatches against the runner ledger, or safely re-dispatch the same immutable key/run identity and rely on the runner's persistent ledger to refuse duplicate UI submission. Do not permanently consume a key solely because the pre-dispatch marker was written. Add crash-injection tests for death immediately after the discovery commit, process-spawn failure, timeout, and recovery both before and after the runner has claimed.

### F2 — P1: watcher uses the selector, but does not validate the full pointer contract before dispatch

The production adapter `authoritative_decide()` delegates to `channel/validate_pointer.py::decide_action()`. That selector is a useful independent fail-closed replay/attempt gate, but it is not the full `validate_pointer()` schema validator. Its identity checks accept any non-empty `delivery_sha` string and do not validate the full required field set, artifact-ref allowlist, timestamp contract, unknown fields, pointer size, or credential-exclusion rules.

Consequently, a malformed pending pointer can pass the selector and reach the UI runner even though it would fail the formal v1.1 pointer contract.

**Required fix:** run the full authoritative `validate_pointer()` against each fetched pointer (including raw-size limits where available) before `decide_action()` and before dispatch. Treat validator absence, import failure, or any validation error as a skip/error, never as permission to execute. Add direct watcher tests for short/non-hex delivery SHA, missing/extra fields, invalid artifact refs, malformed timestamps, and forbidden credential-shaped content.

### F3 — P1: automatic readback can commit a pointer without proving its UI-submission record

`ReadbackPoller._process()` calls `pointer_shape_problems()`, which checks non-empty identity/result fields, a 40-hex review commit SHA, and the derived result-ref path. It then verifies commit ancestry and the result file/header. It does **not** validate the pointer's `submission` record or require:

- `submission.phase == "submitted"`
- `submission.attempt_id == run_id`
- `submission.evidence.kind == "ui_confirmed"`
- a valid UTC evidence timestamp and non-empty bounded detail
- a valid attempt/status/schema combination.

The result file's existence and matching header prove that a review artifact was committed; by themselves they do not prove that the pointer carries the required UI-confirmed submission evidence. `commit_pointer()` checks identity and `status == "replied"`; its transition-validator import is optional, and the transition helper is not a substitute for full validation of the old pointer. Thus a malformed or proof-less `replied` pointer can pass the readback gate and be advanced to `committed` if the review artifact/header otherwise match.

**Required fix:** validate the complete old pointer with the authoritative v1.1 validator before readback/commit, explicitly enforce the submitted UI evidence binding above, and fail closed if the validator cannot be loaded. The committer should independently validate the old pointer and the proposed transition before pushing. Add negative tests showing that missing, malformed, wrong-run, wrong-kind, or invalid-time submission evidence never invokes the committer and never changes the pointer to committed.

### F4 — P2: dispatch outcome is recorded but not acted on

`make_runner_dispatch()` returns a result dictionary for nonzero runner exit and timeout. `ResidentWatcher.poll_once()` serializes that dictionary into the discovery outcome and completes the poll as online; it does not distinguish a successful `done`/safe duplicate from `failed`, `lock_held`, `milestone_write_failed`, or timeout. Together with F1's permanent seen-key rule, operationally failed dispatches become silent terminal discoveries rather than recoverable work.

**Required fix:** classify runner outcomes explicitly, expose failure/degraded status and recovery ownership, and reconcile retryable pre-claim failures without resending a task whose UI submission may have started. Add tests for each runner exit/result class.

## Positive observations

- Pointer reads are pinned to a fetched head SHA in the Git source implementation.
- The watcher has a persistent deduplication ledger, serial polling, bounded poll interval, and fail-closed authoritative selector loading.
- The runner persists its write-ahead `submission_started` marker before the UI send and uses `MilestoneGuard` so failed submitted/replied/done writes abort advancement.
- The readback source verifies that the review commit is an ancestor of the target branch and reads the result artifact from that exact commit.
- `commit_pointer.py` re-fetches origin/master, checks task identity/status, refuses a dirty working tree, edits only the target pointer, and handles an already-committed result idempotently.

These are useful foundations, but they do not close F1–F3.

## E2E acceptance decision

**E2E: NOT ACCEPTED.**

This fixed-SHA source review does not demonstrate a deployed resident watcher discovering a fresh pointer, surviving a crash between discovery and runner claim, performing exactly one real UI submission, automatically validating and committing a UI-proof-bearing reply, or recovering from a short network interruption. More importantly, the source contains the specific fail-closed and recovery gaps above.

Re-request review after F1–F3 are fixed and focused tests are added. Then provide a fixed-SHA runtime evidence bundle covering watcher auto-discovery, crash/restart around dispatch, real UI submission and reply, automatic readback/commit, same-pointer replay, and network disconnect/reconnect. A code-level PASS alone will not substitute for those live E2E observations.

This verdict does not authorize Cue injection, production wiring/traffic, or paid services.
