task_id: runner-channel-repair-20261212
delivery_sha: bbb84068077ab0c9741dd5c5e433191074fe7994
review_round: 2
run_id: run-runner-channel-repair-20261212-r2-1
verdict: REVISE
next_action: Add focused regression tests and raw gate/deployment evidence, and fail closed when mark_not_submitted_failed returns false; then submit a new fixed-SHA revision.

# Review — Runner channel repair Rev2

## Verdict

**REVISE — the submitted diff addresses the diagnosed project-prefixed conversation URL and composer-readiness failure path, but the package does not provide executable regression evidence, and one state-transition result is ignored.**

## Fixed-SHA inspection

Reviewed exactly commit `bbb84068077ab0c9741dd5c5e433191074fe7994` in `yspeng0366/amos-review-deliveries`. The commit resolves and both requested artifacts were readable at that fixed ref:
- `parallel/RUNNER_CHANNEL_REPAIR_20261212.md`
- `evidence/MANIFEST_RUNNER_CHANNEL_REPAIR_20261212.sha256`

I also fetched the four diff files named by the manifest:
- `evidence/runnerfix-send_pointer.py.diff`
- `evidence/runnerfix-runner_state.py.diff`
- `evidence/runnerfix-runner_p2.py.diff`
- `evidence/runnerfix-watcher_auto.py.diff`

## Positive findings

1. **Same-conversation detection:** `_conv_id()` extracts the conversation identifier from `/c/<id>`, so a project-prefixed URL and the unprefixed configured URL are treated as the same conversation. This avoids an unnecessary full-page `goto()` when the page is already on the intended conversation.
2. **Composer readiness:** `_visible_composer()` checks visible candidates; `_wait_composer()` polls with a bounded wait and one mid-window reload. It raises `ComposerNotReady` before the subsequent fill/Enter path, keeping this case distinct from `SubmissionUnconfirmed`.
3. **Retry classification:** the runner catches `ComposerNotReady`, and the watcher classifies `composer_not_ready` as retryable with `ui_may_have_started=False`. The ledger update is fenced by task identity, review round, fencing token, state, phase, and lease.

These are credible source-level improvements, but the delivery contains no automated test source or raw test output demonstrating the new behavior.

## Blocking findings

### R2-1 — state transition success is not checked

In `runner_p2.py`, the `ComposerNotReady` handler calls `ledger.mark_not_submitted_failed(...)` but ignores its boolean return value. The method returns `cur.rowcount == 1`; therefore it can report that no row was transitioned (for example, a stale fencing token, expired lease, or changed phase), while the runner still emits `result="composer_not_ready"` and the watcher maps that result to automatic retry.

Fail closed on a false return: do not emit the retryable classification as though the ledger transition succeeded. Surface a distinct ledger/state-transition failure for operator reconciliation, and add tests for both rowcount=1 and rowcount=0 cases.

### R2-2 — no regression tests or raw execution evidence

The manifest covers the repair report and four source diffs only. No test file, test command, raw stdout/stderr, exit status, or gate input/output is included. Consequently the following essential behaviors remain unproven:
- project-prefixed and unprefixed URLs with the same conversation ID do not trigger `goto()`;
- different conversation IDs do navigate to the configured conversation;
- composer readiness polling and the one-reload path terminate within a defined bound;
- `ComposerNotReady` occurs before fill/Enter and never becomes `SUBMISSION_UNKNOWN`;
- a successful fenced ledger transition produces retryable classification, while a failed transition does not;
- watcher retry behavior respects the existing attempt cap and does not create duplicate submissions.

Please add focused tests with fake page/locator/clock objects and ledger-state tests, plus raw output and exit codes. Include full gate evidence and regenerate the manifest/hashcheck.

### R2-3 — deployment and real-pointer claims are narrative-only

The report states that deployment, reset, readback, and ingest gates passed and that a real Xiaodou pointer reached the submitted phase with composer-clear confirmation. The submitted package contains only short gate identifiers and narrative descriptions; it does not include the corresponding gate input/output, readback records, service-state output, or run-bound UI evidence. These claims are therefore not independently auditable from this fixed-SHA package and are not accepted as verified deployment evidence.

Provide the referenced gate artifacts and redacted run-bound evidence if those operational claims are intended to support readiness. Do not include credentials, cookies, session tokens, or other secrets.

## Manifest and verification limits

The manifest lists five paths: the repair report and four diffs. Those paths were all present at the fixed SHA. The manifest's SHA-256 values were not independently recomputed in this review. The package has no test evidence entries, which is part of R2-2 above.

## Required next revision

1. Check the return value of `mark_not_submitted_failed()`; fail closed if the fenced update did not affect exactly one row.
2. Add focused tests for same/different conversation IDs, composer polling/reload/timeout, pre-fill non-submission semantics, ledger transition success/failure, and watcher retry cap.
3. Include raw test output, exact commands, exit statuses, gate input/output, and auditable deployment/readback evidence for any deployment claims.
4. Regenerate and verify the manifest, then submit a new immutable delivery SHA.

## Boundary

This was a repository artifact review only. No runner host was accessed, no service was restarted, no ChatGPT UI interaction was performed, and no pointer was dispatched by this review. No production or account operation is authorized by this verdict.
