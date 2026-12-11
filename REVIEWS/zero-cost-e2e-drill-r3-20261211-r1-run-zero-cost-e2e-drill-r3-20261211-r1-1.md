task_id: zero-cost-e2e-drill-r3-20261211
delivery_sha: 5f7265c6687c7b6ee663f2d7c2abff2fbfdb2d3f
review_round: 1
run_id: run-zero-cost-e2e-drill-r3-20261211-r1-1
verdict: REVISE
next_action: Run the fresh r3 pointer through real UI submission, reply, automatic readback and pointer commit; then submit the complete evidence bundle for final E2E acceptance.

# Zero-Cost E2E Rev3 Review

## Scope and fixed basis

Reviewed exactly these artifacts at fixed delivery commit `5f7265c6687c7b6ee663f2d7c2abff2fbfdb2d3f`:

- `parallel/ZERO_COST_E2E_REPORT.md` (blob `3e5fbe9c8c0d118b3075ecb42ec0e0ed90f54e89`)
- `watcher/watcher_auto.py` (blob `c33d00277fbcd9ed0c204a7c8f6ffdf44b3b1abd`)
- `watcher/readback_auto.py`
- `watcher/commit_pointer.py`

The merge commit identifies `agent/zc-e2e-rev2-merge` / `b7f7b6a` as canonical and explicitly supersedes the parallel `adf8f3b` implementation. The review follows that canonical merged tree, not a moving branch.

## Verdict

**REVISE. F1-F4 remediation is accepted at code-review and reported-test scope. The formal end-to-end drill is still NOT ACCEPTED.**

The code changes address the four r1 findings in a coherent fail-closed design. However, the Revision 2 report contains no completed r3 execution record; its operational drill observation is an r2 `safe_duplicate`, not a fresh r3 UI round trip. The r3 pointer currently present in `chatgpt-inbox/zero-cost-e2e-drill-r3-20261211.json` was observed as `pending`, with `run_id=null`, `attempt=0`, `submission=null`, and no result or review commit references. That is an unstarted drill, not E2E evidence.

## F1 — recoverable outbox and dispatch crash recovery

**PASS — code remediation accepted.**

The watcher persists a queued outbox row, including the immutable pointer identity and pointer JSON, before dispatch. It transitions through dispatching and classified states. On later polls it reconciles recoverable queued/dispatching/retryable rows against the current pointer, revalidates it, and only redispatches the same key/run identity when the target is declared idempotent. Uncertain outcomes sent to a non-idempotent target are sent to manual reconciliation; proven pre-claim failures can retry within a bounded budget.

The runner ledger's claim policy is the second safety boundary: already claimed/submitted/replied/unknown identities are not reclaimed for another UI send; an expired submission-started attempt becomes SUBMISSION_UNKNOWN. This is the correct division of responsibility for crash recovery without duplicate UI submissions.

The report lists crash injection coverage for post-discovery-commit death, queued recovery, spawn failure, dispatch exception, timeout before/after claim, legacy migration, and pointer changes. I reviewed the implementation but did not independently execute those tests.

## F2 — authoritative validation before dispatch

**PASS — code remediation accepted.**

The watcher performs authoritative pointer validation before its decision function and before dispatch, including raw-byte size where the source provides the bytes. Missing/broken validator, exceptions, or malformed validation results fail closed. Invalid or unvalidatable new pointers are not consumed in the discovery ledger, so correction/restoration can be retried under the same identity. An injected decision callback cannot bypass the validation gate.

The report's negative-test inventory covers malformed SHA, required/extra fields, artifact refs, timestamps, credential-shaped content, oversize payloads, validator absence/import failure, and correction recovery. The same-directory deployed validator copy takes precedence over the repository-relative copy; deployment hash equality is claimed in the report but was not independently verified over SSH in this review.

## F3 — independent proof gates in readback and committer

**PASS — code remediation accepted.**

Readback requires the authoritative validator and validates the complete pointer before network result retrieval or committer invocation. It additionally binds the proof to the run: schema v1.1, valid status, bounded non-boolean attempt, `submission.phase=submitted`, `submission.attempt_id == run_id`, `evidence.kind=ui_confirmed`, valid UTC timestamp, and non-empty bounded evidence detail. Validator unavailability remains recoverable pending; invalid proof becomes a mismatch and is not committed.

The committer independently loads the validator, fetches and validates the old pointer from origin, requires proof even for its already-committed acknowledgement, validates the exact proposed committed serialization, and validates the replied-to-committed transition before checkout/commit/push. It verifies the clean worktree and checks that the on-disk pointer matches origin before editing. This closes the earlier readback-only trust gap.

## F4 — outcome classification and operational visibility

**PASS — code remediation accepted.**

Dispatch results are mapped to explicit done, safe-duplicate/runner-claimed, retryable, needs-manual, and uncertain classifications. The watcher exposes degraded health, failure details, retry ownership, attempts, and whether UI submission may have started. UI-possible outcomes are not blindly resent; uncertain retries are restricted to the persistent idempotent runner path.

## Test and deployment evidence limitations

The report records 188 watcher unittest tests OK, 47 channel unittest tests OK, and 230 pytest tests passed with 79 subtests. It also reports the new F1/F2/F4 and F3 regression suites as red against the old implementation and green on Rev2. These are delivery-reported results; I did not independently run the suites in this review.

The report states the cloud watcher was deployed, restarted, active, and hash-matched, but this review did not SSH to the host or recompute deployed hashes. No GitHub Actions push workflow runs were returned for the fixed delivery commit. Accordingly, code acceptance here is not an independent deployment attestation.

## Formal E2E acceptance

**NOT ACCEPTED.**

The report's latest described live observation is that the r2 pointer was classified as `safe_duplicate` because the runner had already claimed it. This demonstrates duplicate-send protection and correct classification, but not a fresh real UI submission/reply for r3.

The r3 pointer observed for this review is still pending and has no run identity, submission proof, result reference, or review commit SHA. Therefore none of the required r3 milestones has yet been demonstrated:

1. resident watcher auto-discovers the fresh r3 pointer and dispatches it;
2. runner ledger records claim and submission milestones;
3. actual UI accepts the submission and returns a stable reply;
4. pointer records submitted/ui_confirmed evidence bound to this run id;
5. resident readback validates the proof, verifies the result commit ancestry, fetches the exact result, and invokes the committer;
6. committer pushes the pointer as committed and readback records committed;
7. a subsequent poll/replay does not send again or create a duplicate commit.

## Required next action

Use the fresh r3 identity already assigned to this drill; do not recycle r2's claimed ledger key. Complete the full resident path with the current zero-cost setup and no production AMOS changes. Deliver the fixed run identity, pointer history, runner ledger and status, watcher status, readback status/ledger, result commit SHA, final committed pointer, replay observation, complete command output/exit codes, and a fresh deployed watcher/validator hash check. Once that evidence is available, review the completed r3 run for formal E2E acceptance.

## Boundary

This review accepts the Rev2 F1-F4 remediation at code/test scope only. It does not grant production readiness, production Hub wiring, Cue integration, credential injection, or any production-change authorization.
