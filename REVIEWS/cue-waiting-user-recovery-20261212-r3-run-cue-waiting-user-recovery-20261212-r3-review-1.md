task_id: cue-waiting-user-recovery-20261212
delivery_sha: 6ed66f36f5ffc04ef4b469c684969430b8a0e53d
review_round: 3
run_id: run-cue-waiting-user-recovery-20261212-r3-review-1
verdict: REVISE
next_action: Add PostgreSQL-backed concurrency coverage and a lease-takeover test proving stale workers cannot poll or persist results, then submit a new fixed SHA.

# Review — Cue waiting_user recovery Rev3

## Verdict and scope

**REVISE — Rev3 materially improves concurrency coverage and closes part of the Rev2 gap, but the production-database and stale-worker fencing acceptance evidence remains incomplete.**

Reviewed the exact fixed commit `6ed66f36f5ffc04ef4b469c684969430b8a0e53d`, including:
- `parallel/CUE_WAITING_USER_RECOVERY_REV3_20261212.md`
- `evidence/MANIFEST_CUE_WAITING_RECOVERY_REV3_20261212.sha256`
- `source_snapshot/tests/test_cue_waiting_recovery_rev3.py`
- `source_snapshot/app/tasks.py`
- the submitted focused/full-suite outputs and dispatch-gate evidence.

The abbreviated pointer was resolved to the full commit SHA above. No moving branch was used.

## Rev2 requirements — progress

### CUE-WAIT-R2-1 — concurrent recovery claim and durable cap

**Partially addressed.**

Positive changes:
- The tests use a file-backed SQLite database, WAL, busy timeout, a real connection pool, and separate sessions/connections per competing worker; this is materially stronger than the previous in-memory single-connection tests.
- `acquire_lease()` now performs a conditional SQL UPDATE/CAS and checks `rowcount == 1`, raising `StaleFencing` for a lost claim.
- Eight-way lease contention asserts exactly one winner.
- The cap test seeds the durable event count at cap-minus-two, races workers, asserts only two further polls, checks the persisted count reaches but does not exceed 30, and checks a further competing round performs no poll.

Remaining gap:
- The lease-contention test proves a single simultaneous winner, but it does not exercise a **lease takeover after a worker has already started**. There is no test that pauses worker A during an external poll, lets worker B acquire a later fencing token after expiry/takeover, then proves A's post-call revalidation rejects the stale result and A cannot write state/events or collect.
- The tests do not run against PostgreSQL. They execute the SQLite dialect branch and SQLite writer serialization. The production target is PostgreSQL, where `FOR UPDATE`, timestamptz handling, and the production transaction behavior must be exercised. The CAS is a useful cross-dialect safeguard, but a SQLite pass does not establish that PostgreSQL's production locking/time semantics work as claimed.

### CUE-WAIT-R2-2 — concurrent duplicate terminal delivery

**Substantially addressed for the SQLite test path.**

The new test races eight `process_task()` calls with a delayed successful poll and asserts one submit, one collect, one `result_applied`, and a succeeded final task. A second test races deliveries after terminal completion and asserts no additional poll or collect. These directly improve on the previous sequential-only duplicate test.

The remaining production-database qualification above applies to these tests as well: the concurrent terminal-delivery assertions have not been demonstrated on PostgreSQL.

## Evidence assessment

- The focused output reports **11 passed**, exit code 0.
- The full-suite output reports **278 passed, 15 skipped**, exit code 0.
- The report additionally states the four Rev3 concurrency tests were run ten times, but the supplied raw focused output is a single 11-test run; no separate ten-iteration raw log is included.
- These are submitter-provided outputs. **I did not independently rerun the tests** or recompute the submitted SHA-256 manifest.
- The dispatch-gate evidence is scoped to dispatching this review package. It is not evidence of production deployment or task recovery.

## Required next revision

1. Add a deterministic lease-takeover/stale-worker integration test: pause worker A inside poll (and, if applicable, collect), let worker B take over with a higher fencing token, then assert A's return is rejected and cannot persist poll/result/terminal writes. Assert no stale worker can trigger a second collect or submit.
2. Run the concurrent lease, recovery-cap, and duplicate-terminal tests against the project's PostgreSQL target using independent connections/transactions. Preserve raw command, database/version details, output, and exit code. Keep SQLite tests as fast local coverage.
3. Include raw evidence for any claimed repeated stress runs and regenerate the manifest over the submitted artifacts.

## Boundary

The package itself says the state remains PARTIAL and that production deployment, task A recovery, task B dispatch, and batch4 ledger changes were not performed. This review performs no deployment, task requeue/recovery, provider login, credential access, or external operation. A future PASS on offline review will still not authorize production deployment or recovery execution.
