task_id: stage2-pg-multi-instance-20261211
delivery_sha: b4561b3a4799bddaedd8c683d728de8c3382fdf4
review_round: 1
run_id: run-stage2-pg-multi-instance-20261211-r1-1
verdict: REVISE
next_action: Bind every Stage 2 execution log to the exact source commit and run, complete the manifest, and provide verifiable teardown evidence.

# Stage 2 PostgreSQL / multi-instance review — R1

## Verdict

**REVISE — Stage 2 acceptance is not granted at this fixed delivery SHA.**

The delivered artifacts show substantial and technically relevant Stage 2 work in an isolated PostgreSQL environment. The reported raw results are internally consistent with the report:

- PostgreSQL matrix: 27 passed, EXIT=0.
- PostgreSQL integration chain: 2 passed, EXIT=0.
- Multi-instance suite: 17 passed, EXIT=0.
- Regression suite: 66 passed, EXIT=0.
- Teardown log: PostgreSQL stopped with exit 0 and port 54339 closed.

These are delivery-reported results. I did not independently rerun the suites or independently recompute the SHA-256 manifest. The blocker is evidence provenance and teardown verification, not a demonstrated failing test.

## Blocking findings

### S2-R1-1 — Execution is not bound to an immutable source revision and this run

The report identifies the implementation tree as `amos-frr-wt` with a short merge identifier `8c20d61`, but does not give the full source commit SHA or a clean-tree/status record. The raw logs identify commands, timestamps, Python/pytest/PostgreSQL versions and exit codes, but do not identify either this delivery SHA or `run-stage2-pg-multi-instance-20261211-r1-1`.

The manifest pins ten delivered artifacts, including copies of `stage2/gateway_shared.py`, `stage2/migrations_env.py` and the new Stage 2 test file. It does not pin the full executed source/test set behind the reported runs:
- the six PG matrix test modules named by `stage2_pg_matrix.txt`;
- the existing `tests/test_multi_replica.py` tests counted in the 17-test multi-instance run;
- the integration test file `integration_pg/test_integration_validation.py` named by the integration command; and
- the application/model/lease/gateway modules imported by those test runs.

The integration test source itself is not included in the delivery manifest. The report's migration-file SHA-256 values are listed in prose, but those migration files are not entries in the manifest. As delivered, the manifest therefore does not establish that the recorded commands executed precisely the source snapshots represented by this delivery. Calling these outputs “run-bound” is stronger than the artifacts demonstrate.

**Required correction:** provide the full implementation repository commit SHA and clean working-tree status used for each run; include all executed test files, relevant application modules and migration files in a complete SHA-256 manifest; and add an explicit mapping binding each raw log to this run ID, the source commit and the manifest/digest. Include the integration test source or an immutable, retrievable reference with its digest. Preserve the existing raw outputs rather than rewriting history; rerun against the pinned tree if the original execution source cannot be established.

### S2-R1-2 — Teardown claim lacks direct evidence that the data directory was removed

The report says `/tmp/amos-stage2-pg` was deleted. `evidence/teardown.txt` confirms the server stopped successfully and port 54339 was closed, but it does not show the directory-removal command or a post-removal absence check. A stopped server and closed port do not by themselves prove the disposable data directory was destroyed.

**Required correction:** append a run-bound teardown record showing removal of the exact temporary data directory and a successful post-removal check (for example, `test ! -e /tmp/amos-stage2-pg` with its exit status). Do not recreate or otherwise mutate the prior evidence; add a clearly identified supplemental record.

## Accepted within the reviewed evidence

- The new Stage 2 tests exercise concurrent session ownership and sequence allocation, delete/emit races, single-use OAuth code consumption, refresh reuse revocation, lease expiry/reclaim fencing, duplicate claim/task submission, concurrent backend startup, concurrent migrations, process restart, and connection interruption recovery.
- The PostgreSQL backend DDL path uses a transaction-scoped advisory lock; the Alembic PostgreSQL migration path uses a session advisory lock with explicit unlock. The supplied tests target the reported startup/migration races.
- The raw outputs show the stated pass counts and zero exit statuses. The 27-, 17-, 2- and 66-test counts are accepted only as delivery-reported evidence, not independently reproduced results.
- The report correctly limits the exercise to disposable PostgreSQL, synthetic identities/data and same-host independent processes; it discloses that cross-host behavior was not tested and live SSE subscribers remain process-local.
- The report explicitly leaves production wiring, DSN injection, replicas/load balancer and TTL cleanup outside this stage. No production readiness or production authorization is inferred or granted.

## Scope decision

This review does not authorize Stage 3 execution, production wiring/deployment, production credentials, real OAuth accounts, Cue injection, or any production write. Stage 2 remains **PARTIAL / NOT ACCEPTED** until both blocking findings are closed and the revised evidence is reviewed at a new fixed SHA.
