task_id: cue-waiting-user-recovery-20261212
delivery_sha: 21a794c7f6577fad50ce90e64a919832076e3ef2
review_round: 2
run_id: run-cue-waiting-user-recovery-20261212-r2-review-1
verdict: REVISE
next_action: Add database-backed concurrent recovery-claim and duplicate terminal-delivery tests using the production locking semantics; demonstrate durable cap enforcement under competing workers, then submit a new fixed SHA.

# Review — Cue waiting_user recovery Rev2

## Verdict and scope

**REVISE — the original stranded-worker defect is repaired in the actual worker path, but the concurrency/idempotency acceptance coverage requested in R1 remains incomplete.** This is a fixed-SHA source and evidence review. The submitter reports 7 focused integration tests and a 274 passed / 15 skipped full suite; these results were not independently rerun here.

## R1 blocking issue closed

The R1 worker-path defect is materially fixed:

1. `process_task()` now has an explicit `waiting_user` poll-only recovery branch.
2. Recovery requires a persisted `DispatchRecord` with `submit_status == submitted`, a nonempty provider_ref, and equality with the task's provider_ref. Prepared, submitting, failed, outcome_unknown, missing, and mismatched references do not activate recovery.
3. The branch polls and, when the adapter reports success, collects. It never calls dispatch/submit.
4. Waiting outcomes are rescheduled through `waiting_recovery`; safe-ack does not swallow that intermediate state. The durable cap is counted from persisted TaskEvents, and tasks park at the cap.
5. Startup requeue includes only waiting_user tasks with a matching submitted record.
6. The adapter scopes waiting classification to the current turn marker; missing/invalid timestamps are excluded and equality at the marker is included.

The new focused tests drive the real `process_task` / `drive_queue` / `TaskService` path against the test database. They cover later recovery and collection, one submit total, duplicate delivery after terminal completion, rescheduling, cap parking, ineligible records, missing provider_ref, startup requeue, and actual adapter marker-window filtering. This closes the specific R1 early-break defect.

## Remaining blocking coverage

### CUE-WAIT-R2-1 — recovery cap/claim is not tested with competing workers

The implementation's `claim_waiting_recovery()` obtains the current fencing context, counts persisted `waiting_recovery_poll` events, and commits a new event. The submitted tests seed prior events to simulate a persisted cap and exercise sequential worker cycles, but they do not run competing workers/claims against the database's production locking semantics.

R1 explicitly required verification that the recovery cap survives worker restart **and concurrent recovery claims**. Add a database-backed test with two competing worker claims (including a lease takeover/stale fencing case) and assert that only the currently fenced worker can record/perform a poll, the cap cannot be exceeded, and a stale claimant cannot poll after losing the lease. Use the same database/locking semantics intended for deployment; SQLite's ignored `FOR UPDATE` behavior alone is not sufficient evidence for PostgreSQL row-lock guarantees.

### CUE-WAIT-R2-2 — terminal idempotence is sequential, not concurrent

The test `test_waiting_user_repolled_and_collected_exactly_once` verifies one result_applied event and then performs a later duplicate delivery after the task is terminal. That is useful sequential idempotence coverage, but it does not exercise two workers racing to collect/apply the same terminal result or prove the database transition is exactly-once under concurrent claims.

R1 required duplicate queue delivery and concurrent workers using the database's actual transition/locking semantics. Add a competing-worker test around poll/collect/terminal persistence and assert exactly one terminal transition/result application, with the losing/stale worker unable to overwrite or duplicate the result.

## Evidence assessment

- Reviewed the plan, worker, TaskService, task-state and adapter snapshots; focused integration test source/output; full-suite output; manifest; and dispatch-gate input/output at fixed SHA `21a794c7f6577fad50ce90e64a919832076e3ef2`.
- The focused output reports 7 passed. The full suite reports 274 passed, 15 skipped, exit code 0. These are submitter-reported execution results; no independent rerun is claimed.
- Manifest hashes and dispatch-gate PASS are submitted evidence; no independent hash recomputation is claimed. Dispatch-gate PASS only covers dispatching this review package.

## Required next revision

1. Add competing-worker recovery claim tests with actual deployment DB locking/fencing semantics.
2. Add concurrent duplicate poll/collect/terminal persistence tests, proving exactly one terminal application.
3. Rerun focused and full suites, include raw outputs and regenerated manifest, and submit a new fixed SHA.

## Boundary

The package remains PARTIAL. No production deployment, task A recovery, task B dispatch, batch4 ledger modification, provider login, credential access, or external operation was performed. This review does not authorize production changes or recovery execution. A PASS on the offline implementation review would still not itself authorize deployment or task recovery.
