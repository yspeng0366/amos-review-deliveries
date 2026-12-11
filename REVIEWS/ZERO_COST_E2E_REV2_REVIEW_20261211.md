# Zero-Cost E2E Rev2 Review

- Review date: 2026-12-11
- Review target: canonical Rev2 implementation merged from `agent/zc-e2e-rev2-merge`
- Fixed implementation commit: `5f7265c6687c7b6ee663f2d7c2abff2fbfdb2d3f`
- Delivery branch head supplied for this review: `4c74c67b5cee418c278c49b1dd43618e37a3e615`
- Merge note: `parallel/ZERO_COST_E2E_REPORT.md`, Revision 2 and merge note
- Verdict: **REVISE — F1-F4 remediation accepted at code/test scope; formal E2E NOT ACCEPTED**

## Executive decision

Rev2 materially closes the four findings from the r1 review at the implementation level:

- F1 recoverable outbox and restart reconciliation: PASS by code inspection.
- F2 full authoritative pointer validation before dispatch: PASS by code inspection.
- F3 independent submission-proof gates in readback and committer: PASS by code inspection.
- F4 explicit dispatch outcome classification and degraded-state visibility: PASS by code inspection.

The delivered test evidence is internally consistent with those changes: watcher unittest discovery reports 188 tests OK; channel unittest discovery reports 47 tests OK; pytest reports 230 passed and 79 subtests passed. The new lane-A and lane-B regression suites are also reported red against the pre-fix implementation and green against Rev2.

This review did not independently execute the test suites, build/deploy the runner, SSH to the cloud host, or recompute deployed file hashes. The logs and deployment observations are therefore treated as delivery evidence, not independent execution evidence. No GitHub Actions push workflow runs were returned for the fixed merge commit.

**Formal E2E remains NOT ACCEPTED.** The r2 pointer has not completed the required real UI submission -> reply -> automatic readback -> committed-pointer chain. A safe-duplicate result is evidence that replay protection refused another send; it is not evidence that this r2 drill completed a fresh UI round trip.

## Fixed review basis and merge reconciliation

The review inspected the canonical implementation at merge commit `5f7265c6687c7b6ee663f2d7c2abff2fbfdb2d3f`, not a moving branch. The merge commit message states that branch `agent/zc-e2e-rev2-merge` (source commit `b7f7b6a`) is canonical and supersedes the parallel `adf8f3b` implementation.

The supplied master head `4c74c67b5cee418c278c49b1dd43618e37a3e615` is one commit ahead of the merge commit. Its only changed file is `chatgpt-inbox/zero-cost-e2e-drill-r2-20261211.json`; it corrects `delivery_sha` from the superseded `adf8f3bd5fd04496aae3a31b078a4ddc2e6145df` to the canonical merge SHA `5f7265c6687c7b6ee663f2d7c2abff2fbfdb2d3f`. This correction is accepted.

## Finding-by-finding review

### F1 — dispatch crash recovery / recoverable outbox

**PASS — remediation accepted.**

`watcher_auto.py` now persists a queued row with the immutable run identity and pointer data before dispatch, transitions through dispatching, and records classified terminal or recoverable states. On later polls, recoverable rows are reconciled against the current pointer: invalid pointers go to manual handling, superseded/non-pending pointers are not resent, and still-pending rows are dispatched with the same run identity.

The recovery policy distinguishes provably pre-claim failures from uncertain outcomes. Uncertain redispatch is allowed only for the idempotent runner path; the runner's persistent ledger refuses a second UI submission for an already claimed key. Non-idempotent uncertain dispatches go to manual reconciliation. Retry attempts are bounded, with lock-held handled separately.

The inspected `runner_state.py::claim()` confirms that an existing live claim, a prior submission-started/submitted/replied/unknown phase, or a non-retryable history returns no claim. An expired submission-started attempt is converted to SUBMISSION_UNKNOWN rather than reclaimed for another send.

The crash-injection coverage described in the report includes death after discovery commit, queued-row restart recovery, spawn failure, timeout before/after runner claim, legacy-row migration, and pointer changes during recovery.

### F2 — full pointer validation before dispatch

**PASS — remediation accepted.**

The watcher now invokes the authoritative `validate_pointer()` on each fetched pointer, including raw source bytes when available, before the decision function and before dispatch. Validator absence, import failure, exception, or a non-list result fails closed. Invalid or unvalidatable new pointers are not entered into the discovery ledger, allowing a corrected pointer or restored validator to be reconsidered under the same key.

The implementation also prevents an injected decision function from bypassing the validation gate. The negative-test inventory covers malformed SHA, missing/extra fields, invalid artifact references, timestamps, credential-shaped content, oversize input, validator failure, and recovery after the pointer is corrected.

Residual operational note: the loader prefers a deployment copy of `validate_pointer.py` alongside the watcher over the repository's `channel/validate_pointer.py`. The report says the deployed copy's SHA matches the repository copy, but this review did not independently SSH to verify that hash. Deployment should continue to assert this equality.

### F3 — submission-proof gate before readback/commit

**PASS — remediation accepted.**

Both `readback_auto.py` and `commit_pointer.py` require the authoritative v1.1 validator and fail closed if it cannot be loaded or returns an invalid result. The readback gate validates the full pointer and requires the explicit binding: status replied, attempt in range and not bool, submission phase submitted, submission attempt_id equal to run_id, evidence kind ui_confirmed, valid UTC-Z timestamp, and non-empty bounded detail. It performs this before fetching the result or invoking the committer.

The committer independently validates the old replied pointer, validates the proposed committed pointer, and validates the replied-to-committed transition before push. Its already-committed path also requires valid submission proof; it does not rubber-stamp a proof-less committed pointer. The optional transition-validator bypass is removed.

The report's 46 negative sub-cases and the corresponding readback/committer tests target the previously identified proof bypasses. Code inspection confirms the independent gates are present.

### F4 — dispatch outcome classification

**PASS — remediation accepted.**

Runner outcomes are mapped to explicit classifications and recovery ownership. Proven pre-send outcomes are retryable; safe duplicates are terminal runner-claimed outcomes; outcomes where the UI may have started are not blindly resent and are assigned to manual reconciliation. Timeout/exception/unparseable outcomes are retried only through the idempotent runner path. Status and poll summaries expose degraded health, failures, recoverable totals, attempts, classification, recovery owner, and whether UI submission may have started.

The report includes tests for runner result classes, spawn failure, timeout, lock-held recovery, milestone-write failure, failed runner outcomes, and safe-duplicate handling.

## Formal E2E acceptance gate

**NOT ACCEPTED — the r2 drill has not demonstrated the complete chain.**

At the supplied master head `4c74c67b5cee418c278c49b1dd43618e37a3e615`, the pointer `chatgpt-inbox/zero-cost-e2e-drill-r2-20261211.json` now correctly references the canonical delivery SHA, but its actual state is still:

- `status: pending`
- `run_id: null`
- `attempt: 0`
- `submission: null`
- `result_ref: null`
- `review_commit_sha: null`

The report says a fresh r2 pointer was reconciled as `safe_duplicate` because the runner had already claimed it. That is consistent with replay protection doing its job, but it is not a fresh successful submission. The pointer has no submitted/UI-confirmed proof, no review result reference, and no review commit SHA. The readback poller processes replied pointers only, so this pointer cannot have passed the automatic readback/commit gate in its current state.

The report itself correctly leaves formal acceptance to the reviewer. This review agrees with that limitation.

## Required next drill

Do not reuse the r2 identity: its runner ledger key has already been claimed and the safe-duplicate path is expected to refuse another UI send.

Create a fresh pointer, for example task id `zero-cost-e2e-drill-r3-20261211`, with:

- `delivery_sha = 5f7265c6687c7b6ee663f2d7c2abff2fbfdb2d3f`
- `review_round = 1`
- `status = pending`, `run_id = null`, `attempt = 0`, `submission = null`
- artifact references pinned to the canonical Rev2 implementation/report.

Then capture one complete, automatically driven run:

1. Watcher discovers the fresh pointer and records the outbox state and dispatch identity.
2. Runner ledger records claim, submission_started, submitted, replied, and done, with the actual UI confirmation and reply.
3. Pointer transitions to replied with `submission.phase=submitted`, `submission.attempt_id=run_id`, and `submission.evidence.kind=ui_confirmed`.
4. Resident readback automatically validates the proof, verifies the review commit is an ancestor, reads the result at that exact commit, and invokes the committer.
5. Committed pointer is pushed and read back as `status=committed`; readback ledger records committed.
6. A subsequent watcher/readback poll and same-pointer replay produce no second UI send and no duplicate commit.

Deliver the fixed SHA, pointer history, runner ledger/status, watcher status, readback status/ledger, result commit, and complete command outputs. Include a fresh deployment hash check for both `watcher_auto.py` and the authoritative validator copy. Keep production AMOS untouched and retain the zero-added-cost boundary.

## Final verdict

**REVISE — F1/F2/F3/F4 remediation accepted at code and delivered-test scope. Formal E2E NOT ACCEPTED pending a fresh r3 real UI round trip and automatic readback/commit proof.**

This verdict does not imply production readiness, production Hub wiring, Cue integration, or authorization for any production change.
