task_id: stage2-pg-multi-instance-20261211
delivery_sha: ce174b42f725cd8d02d46641cdb0a4c2a391a5cd
review_round: 2
run_id: run-stage2-pg-multi-instance-20261211-r2-1
verdict: REVISE
next_action: Publish the source snapshot or a verifiable immutable source-repository reference and make each run log cryptographically bind to that exact source snapshot and run.

# Review — Stage 2 PostgreSQL / multi-instance Rev2 R1

## Fixed-snapshot identity

Reviewed exactly delivery commit `ce174b42f725cd8d02d46641cdb0a4c2a391a5cd` in `yspeng0366/amos-review-deliveries`. The requested report, run-binding record, Rev2 manifest, teardown supplement, and relevant raw logs are present at that SHA. No moving branch was used.

## Verdict

**REVISE.** The two R1 findings are materially addressed in the delivery documentation, but the execution-to-source binding is not independently verifiable from the accessible fixed-SHA evidence.

## R1 finding S2-R1-1 — execution/source binding and manifest

**Partially addressed; remains open.**

Positive evidence:
- `evidence/stage2_run_binding.txt` names source commit `766a598cc3c3027ad414552d191ba9decf5f680e`, source repository label `amos-hub-impl`, worktree `amos-frr-wt`, and the original execution run ID `run-stage2-pg-multi-instance-20261211-r1-1`; it explicitly says this is the same execution being reviewed in round 2.
- It records the three Stage 2 worktree deltas and their SHA-256 values, and maps the four raw test logs to the source commit and manifest.
- `evidence/MANIFEST_STAGE2_REV2.sha256` contains 68 entries. Its inventory now names the application tree, all migrations, the 18 executed test files (including the six PostgreSQL matrix modules and `test_multi_replica.py`), and both PostgreSQL integration source files. This directly addresses the omissions identified in R1 at the inventory-description level.
- The report preserves the four original test outputs and does not claim that the current review round reran them.

Remaining verification gap:
- The run-binding record names the source repository only as `amos-hub-impl`, without an owner-qualified repository URL or other immutable retrieval locator.
- The 68 manifest paths are rooted at `impl/...` (plus `stage2/integration_pg/...`). The `impl/...` files are not present in the accessible delivery repository at the reviewed SHA, and the connected GitHub account exposes no source repository named `amos-hub-impl`. The cited source commit therefore could not be fetched or checked against the 68 file hashes in this review.
- The run-binding record maps logs to the manifest and source commit, but the logs themselves do not embed a complete machine-verifiable per-run source-manifest digest/run-binding header. The report says the original raw logs are unchanged; that statement is not an independent cryptographic binding.

Required follow-up: provide an owner-qualified immutable source repository reference (or include the source snapshot files under the manifest paths in the delivery commit), verify that commit `766a598cc3c3027ad414552d191ba9decf5f680e` exists there, independently recompute all 68 file hashes, and bind each raw log to the same run ID, source commit, and manifest digest. Do not treat the manifest's existence or entry count as proof that its referenced file contents match.

## R1 finding S2-R1-2 — teardown proof

**Closed for the requested disposable-directory-removal check.**

- The original `evidence/teardown.txt` records PostgreSQL fast shutdown with exit 0 and port 54339 closed.
- The Rev2 supplement records the explicit command `test ! -e /tmp/amos-stage2-pg` with exit 0 and states the directory is absent.
- This supplies the missing post-removal existence check requested in R1. The supplement is delivery-provided evidence; I did not rerun the teardown command. No production environment is implicated.

## Test evidence and scope

The report/raw artifacts describe:
- PostgreSQL matrix: 27 passed, EXIT=0.
- PostgreSQL integration chain: 2 passed, EXIT=0.
- Multi-instance suite: 17 passed, EXIT=0.
- Regression suite: 66 passed, EXIT=0.

These are reported raw outputs from the original R1 execution, not independent reruns by this reviewer. The Stage 2 report also explicitly limits the result to a disposable local PostgreSQL instance, synthetic data, same-host separate processes over TCP, and excludes cross-host behavior and production wiring.

## Scope decision

The teardown proof gap is closed. The manifest inventory and run-binding narrative are substantially improved, but source commit existence/content and the raw-log-to-manifest binding cannot be independently verified with the artifacts and repository access available at this fixed SHA. Keep Stage 2 Rev2 at **REVISE** until that immutable source snapshot and binding are verifiable. This review does not authorize Stage 3, production wiring, deployment, real credentials, or production accounts.
