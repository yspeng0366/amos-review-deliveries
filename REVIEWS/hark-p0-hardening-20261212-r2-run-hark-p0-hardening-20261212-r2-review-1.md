task_id: hark-p0-hardening-20261212
delivery_sha: 334cf8bf23e46bee66fb843b1bcfb2ba443ad781
review_round: 2
run_id: run-hark-p0-hardening-20261212-r2-review-1
verdict: REVISE
next_action: Add an explicit event-order assertion proving the directory-fd fsync event occurs after the committed row is visible and before claim() returns True; rerun the P0 test and full 39+16+11 suite, then submit a new fixed SHA.

# Review — Hark connector P0 hardening Rev2

## Verdict and scope

**REVISE — both R1 functional gaps are substantively addressed; one required assertion in the directory-fsync regression remains implicit rather than asserted.** This is a fixed-SHA offline source/evidence review. The reported 39 transport + 16 secret-file + 11 P0 tests are submitter-provided results and were not independently rerun here.

## R1 findings

### HARK-P0-R1-1 — post-POST crash window: CLOSED

The new `test_post_post_crash_restart_unknown_zero_second_post` launches a child process that runs health and `send_once()`, records one mock POST, receives an accepted response, and exits via `os._exit(0)` before result persistence. A fresh client/ledger then retries the same key and gets explicit `unknown / duplicate_suppressed`; the per-process call list contains no POST and the cross-process counter remains exactly one. This directly exercises the previously missing post-POST/pre-result-persistence crash window and does not falsely reconstruct success.

### HARK-P0-R1-2 — directory descriptor identity and commit visibility: substantially closed

The strengthened `test_claim_fsyncs_directory` now inspects the fd passed to `os.fsync` with `fstat`, and verifies it is the ledger directory by directory mode and matching device/inode. Its `_fsync_dir` spy queries the attempts row through an independent SQLite connection before invoking the real directory fsync, establishing that the committed row is already visible when directory fsync begins. The test also records a `claim_returned` event.

**Remaining narrow gap:** the test asserts that the directory-fd fsync event exists and that `dir_fsync_row_visible` precedes `claim_returned`, but it does not explicitly assert the fsync event's index is after row visibility and before `claim_returned`. The current synchronous call structure does perform the real fsync before `claim()` returns, but R1 specifically required the test to assert that ordering. Please make the test prove it directly, e.g. record a distinct event after the real directory fsync returns and assert:

- committed-row-visible < directory-fsync-completed < claim-returned;
- the fsync fd for that event has the ledger directory's device/inode and is a directory.

This is a narrow test assertion gap, not evidence that the implementation currently returns before fsync.

## Other evidence reviewed

- Fixed-SHA plan, P0 test source, mock transport implementation, manifest, raw test output, hashcheck, and gate input/output.
- Submitted output reports 39 transport tests passed, 16 secret-file tests passed, and 11/11 P0 tests passed; each reported exit code is zero.
- The manifest/hashcheck are submitted integrity evidence; no independent local hash recomputation is claimed.
- The dispatch-gate PASS applies only to dispatching this offline review package. It does not establish Hark platform acceptance or live connectivity.

## Required next revision

1. In `test_claim_fsyncs_directory`, record directory-fsync completion after the real `os.fsync(dir_fd)` returns.
2. Explicitly assert committed-row-visible < directory-fsync-completed < claim-returned, and bind the completion event to the verified directory fd identity.
3. Rerun the P0 regression and the full 39 + 16 + 11 suites, preserve raw outputs/exit codes, regenerate manifest/hashcheck, and submit a new fixed SHA.

## Boundary

No login, credential/secret entry, real message send, production connection, or external account action was performed. This verdict does not authorize Stage A, Stage B, or production wiring. Any live Hark activity remains subject to its separate plan review and contemporaneous user authorization.
