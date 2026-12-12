task_id: hark-p0-hardening-20261212
delivery_sha: 145b48fc52eaf7cf9fa48fc6f798f9486e432c50
review_round: 3
run_id: run-hark-p0-hardening-20261212-r3-review-1
verdict: REVISE
next_action: Add the secret-file test and implementation sources to the Rev3 manifest, regenerate hashcheck, and resubmit at a new fixed SHA.

# Review — Hark connector P0 hardening Rev3

## Verdict and scope

**REVISE — both previously identified behavioral/test gaps are now addressed in the submitted source, but the integrity manifest does not cover the full 66-test evidence set.**

This is a fixed-SHA offline source/evidence review of `145b48fc52eaf7cf9fa48fc6f798f9486e432c50`. The submitted test output reports 39 transport + 16 secret-file + 11 P0 tests passed, all with EXIT=0. These are submitter-provided results; the suites were not independently rerun in this review.

## R2 findings

### HARK-P0-R2-1 — directory-fsync event ordering: CLOSED

The Rev3 `test_claim_fsyncs_directory` now records a distinct `dir_fsync_completed` event only after the real `os.fsync(fd)` returns. The event is tied to an fd whose `fstat` reports a directory and whose device/inode match the verified ledger directory. The test explicitly asserts:

`dir_fsync_row_visible < dir_fsync_completed < claim_returned`.

The row-visibility event is recorded by the `_fsync_dir` spy after querying the attempts table through an independent SQLite connection; the completion event is recorded by the `os.fsync` spy after the real fsync returns. This directly addresses the narrow R2 assertion gap.

### HARK-P0-R2-2 — post-POST/pre-result-persistence crash: CLOSED

The existing `test_post_post_crash_restart_unknown_zero_second_post` launches a child process that performs health and a mock POST through `send_once()`, records and fsyncs one POST in a counter, receives an accepted response, and terminates with `os._exit(0)` before any result persistence. A newly constructed client then retries the same key and must return explicit `unknown / duplicate_suppressed`; the aggregate POST count remains exactly one. This is materially different from the earlier claim-only/pre-POST crash simulation and covers the requested ambiguity window.

## Remaining blocking finding

### HARK-P0-R3-1 — manifest omits source for the 16-test secret-file suite

The raw test output includes a 16-test run of `test_hark_stageB_secret_file.py`. Both that test source and its implementation, `hark_stageB_secret_file.py`, are present at the fixed delivery SHA and were readable during this review. However, neither path appears in `evidence/MANIFEST_HARK_P0_HARDENING_REV3_20261212.sha256` or the corresponding hashcheck output.

The current manifest/hashcheck therefore covers the transport source, P0 test source, raw output, report, and gate files, but does not bind the source code for one of the three reported test suites. The raw output's 16 passing results cannot be tied to exact source bytes by the submitted manifest. Add both omitted source paths to the manifest, regenerate the hashcheck, and preserve the revised files at a new fixed delivery SHA.

## Evidence assessment

- The exact requested report, manifest, P0 test source, mock transport source, secret-file test source and implementation, raw test output, hashcheck, and gate input/output were inspected at the fixed SHA.
- The submitted output reports 39 + 16 + 11 = 66 passing tests, with three EXIT=0 results. No independent test execution is claimed.
- The manifest and hashcheck contents were inspected, but their SHA-256 values were not independently recomputed in this review.
- The gate output's `dispatch-gate: PASS scope=dispatch` is limited to dispatching the offline review package. It does not establish Hark platform acceptance, live connectivity, or authorization for live actions.

## Required next revision

1. Add `evidence/test_hark_stageB_secret_file.py` and `evidence/hark_stageB_secret_file.py` to the manifest.
2. Regenerate the manifest/hashcheck and ensure the raw 66-test output remains associated with the exact source revision.
3. Submit the complete revised evidence at a new fixed SHA for review.

## Boundary

No login, credential/secret entry, real message send, production connection, or external account action was performed. This verdict does not authorize Stage A, Stage B, or production wiring. Any live Hark activity remains subject to its separate plan review and contemporaneous user authorization.
