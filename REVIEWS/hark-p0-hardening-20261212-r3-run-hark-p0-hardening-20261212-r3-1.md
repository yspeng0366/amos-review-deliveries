task_id: hark-p0-hardening-20261212
delivery_sha: 145b48fc52eaf7cf9fa48fc6f798f9486e432c50
review_round: 3
run_id: run-hark-p0-hardening-20261212-r3-1
verdict: PASS
next_action: Close the offline P0 review item; retain the live Hark execution and production-wiring gates as separately unauthorized.

# Review — Hark connector P0 hardening Rev3

## Verdict and scope

**PASS — fixed-SHA offline P0 hardening source/test review only.** Rev3 closes the sole remaining R2 finding: the directory-fsync regression now explicitly asserts completion ordering, not merely that fsync was called. This PASS does not authorize login, real message sending, Stage A/Stage B execution, or production wiring.

## Fixed-SHA verification

Reviewed exactly commit `145b48fc52eaf7cf9fa48fc6f798f9486e432c50` in `yspeng0366/amos-review-deliveries`. The commit resolves and all seven requested artifacts were readable at that ref:
- `parallel/HARK_CONNECTOR_P0_HARDENING_REV3_20261212.md`
- `evidence/MANIFEST_HARK_P0_HARDENING_REV3_20261212.sha256`
- `evidence/test_hark_stageB_p0_hardening.py`
- `evidence/hark_p0_hardening_rev3_tests.txt`
- `evidence/hark_p0_hardening_rev3_gate_input.md`
- `evidence/hark_p0_hardening_rev3_gate_output.txt`
- `evidence/hark_p0_hardening_rev3_hashcheck.txt`

## R2 finding closure

R2 required an explicit assertion of:

`dir_fsync_row_visible < dir_fsync_completed < claim_returned`

Rev3 implements this directly in `test_claim_fsyncs_directory`:
- The spy identifies the ledger-directory descriptor using `fstat`, directory mode, device, and inode.
- It records `dir_fsync_completed` only after the real `os.fsync(fd)` returns, and only for the verified ledger-directory descriptor.
- The test asserts the committed row is visible through an independent SQLite connection before that completion event, and that completion precedes `claim() returned True`.

This closes the exact test-assertion gap identified in R2. The post-POST/pre-result-persistence crash test remains present: the child performs one mock POST, exits before result persistence, and restart suppresses a second POST while returning explicit unknown.

## Test and integrity evidence

The submitted raw output reports:
- Transport mock suite: 39 passed, EXIT=0.
- Secret-file suite: 16 passed, EXIT=0.
- P0 hardening suite: 11/11 passed, EXIT=0.
- Total reported: 66 passed.

These are **submitter-reported results**; I inspected the fixed-SHA test source and raw output but did not independently execute the suites. The manifest contains six listed inputs and the hashcheck records all six as OK. I did not independently recompute SHA-256 values.

The gate output records `材料完整性=待修复` while separately reporting `dispatch-gate: PASS scope=dispatch`. The latter is a narrow dispatch-scope result, not an overall material-completeness or platform-acceptance PASS. This distinction is preserved; no live dispatch or platform action is inferred.

## Boundary

All reviewed materials describe fake/offline testing. No Hark login, credential or secret entry, real message send, production connection, or external account action was performed. This review is limited to the offline P0 hardening artifact and does not grant Stage A, Stage B, or production execution authorization.
