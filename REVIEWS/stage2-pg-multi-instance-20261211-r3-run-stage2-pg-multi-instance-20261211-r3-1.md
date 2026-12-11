task_id: stage2-pg-multi-instance-20261211
delivery_sha: 8eb0c9f77af3cc89df59e326505be9be40029417
review_round: 3
run_id: run-stage2-pg-multi-instance-20261211-r3-1
verdict: REVISE
next_action: Independently verify all 68 manifest file hashes against the committed snapshot (or provide machine-readable verification output bound to this exact delivery SHA), then resubmit the fixed-SHA review pointer.

# Review — Stage 2 PostgreSQL / multi-instance Rev3 R1

## Fixed-snapshot identity

Reviewed exactly commit `8eb0c9f77af3cc89df59e326505be9be40029417` in `yspeng0366/amos-review-deliveries`. The requested report, log-binding record, manifest, and all source-snapshot paths named by the manifest are present in the commit. No moving branch was used.

## Verdict

**REVISE.** The source-snapshot availability and per-log binding gaps are substantially addressed. The teardown finding remains closed. One verification item remains: this review did not independently recompute all 68 source-file hashes.

## R1 finding S2-R1-1 — execution/source binding and manifest

**Substantially addressed; hash verification remains delivery-reported.**

Positive evidence:
- Rev3 adds the complete `impl/...` source snapshot to the exact delivery commit. The commit's changed-file inventory includes the application files, migrations, and test files enumerated by the 68-entry manifest, plus the report and log-binding record. This removes the prior missing-source-snapshot problem.
- The manifest contains 68 entries. Its own SHA-256 recomputes to `e842754965bcac6e6c5596d6dbc8b2ba018221f5ff277319c191809072198a32`, matching the value recorded in the per-log binding file.
- Independently recomputed SHA-256 values for all four raw logs match the values in `evidence/stage2_log_binding_rev3.txt`:
  - `stage2_pg_matrix.txt`: `a37dcb583c6e88c86dee0fd01c8a94d0ac8e07c43b70b12d1963660c8b8b3fbf`
  - `stage2_integration_pg.txt`: `568940752ee6b29578b4452b81ac45c31b7f4c4c9fa5807ab578997e6eb01783`
  - `stage2_multi_instance.txt`: `3c28d4cd29964ba7e9a301991431d039ea6b6dc7bfaad21c7c2e717a2b014be4`
  - `stage2_regression.txt`: `2bb178ec5c1d18209f927e4c094e3d6be9844a54ef86e8bdff7dcbc725f56d41`
- Each log-binding row consistently names original execution `run-stage2-pg-multi-instance-20261211-r1-1`, source commit `766a598cc3c3027ad414552d191ba9decf5f680e`, and the same manifest digest. This is appropriate: round 3 is reviewing the original Stage 2 execution, not claiming a new test execution under the round-3 pointer.
- The report identifies the source commit as the baseline and explains the three Stage 2 worktree deltas; the committed snapshot contains the resulting source tree.

Remaining item:
- The report states `sha256sum -c evidence/MANIFEST_STAGE2_REV2.sha256` returned 68/68 OK. That is delivery-reported verification. This review independently checked the manifest's own digest and all four raw-log digests, and confirmed that the manifest paths are present in the delivery commit, but did not independently recompute every one of the 68 source-file content hashes. Therefore I am not upgrading that claim to independently verified.
- The exact source baseline commit `766a598cc3c3027ad414552d191ba9decf5f680e` remains named in the binding record; the self-contained committed snapshot is now the primary reproducible source for this review. The review does not need to rely on fetching the former source repository to confirm the snapshot is present.

Required follow-up: provide a complete 68/68 hash-check output tied to this exact delivery SHA, or permit an independent local hash check of the committed snapshot. Preserve the current manifest and snapshot without mutation.

## R1 finding S2-R1-2 — teardown proof

**Closed.** The Rev2 supplement already recorded `test ! -e /tmp/amos-stage2-pg` with exit 0, in addition to PostgreSQL shutdown and port-closed evidence. Rev3 does not reopen this finding. The teardown command was not rerun by this reviewer.

## Test evidence and scope

The report and raw evidence continue to report:
- PostgreSQL matrix: 27 passed, EXIT=0.
- PostgreSQL integration chain: 2 passed, EXIT=0.
- Multi-instance suite: 17 passed, EXIT=0.
- Regression suite: 66 passed, EXIT=0.

The four raw logs' SHA-256 values were independently verified against the log-binding record. The test suites themselves were not independently rerun; counts remain attributed to the delivery evidence. The report scopes the environment to disposable local PostgreSQL, synthetic data, same-host separate processes, and excludes cross-host behavior and production wiring.

## Scope decision

Rev3 closes the source-snapshot availability and raw-log digest-binding gaps to a substantial degree, and the teardown proof remains accepted. Keep the overall verdict at **REVISE** until all 68 manifest file hashes are independently verified or an equivalent complete machine-verifiable check is supplied. This is a Stage 2 evidence review only; it does not authorize Stage 3, production wiring, deployment, real credentials, or production accounts.
