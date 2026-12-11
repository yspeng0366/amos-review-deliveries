# P0-C2 Implementation Revision 3 — Independent Fixed-SHA Review

- Review date: 2026-12-11
- Delivery repository: `yspeng0366/amos-review-deliveries`
- Fixed delivery commit: `c3086db94d6214d7ffed1b78eb1c310e7e4968fe`
- Delivery report blob: `1f285f5a6b7bbb8676b1197c342b9a04f650ff39`
- Implementation snapshot HEAD: `d1cdf664f5c9157b8390dd4b424b14e85329800a`
- Parent implementation: Revision 2 `15c16e0e66b3bb4d2c7af428599a5a0890576524`
- Scheme baseline: P0-C2 Revision 5, scheme review PASS
- Prior review: `REVIEWS/P0C2_IMPLEMENTATION_REVISION2_REVIEW_20261211.md`, commit `84f25b816a4c0f33a49d98d9c61010cd874f23ad`
- **Verdict: REVISE — P0-C2 implementation acceptance remains withheld.**

## 1. Executive verdict

Revision 3 materially and convincingly addresses the prior storage-I/O deadline finding. The absolute monotonic deadline is passed into storage operations; MinIO request timeouts use the remaining budget; multipart create/part/complete/HEAD share one deadline; LocalStorage checks the deadline between chunks; upload and download have bounded worker-thread boundaries. The new real-HTTP fault server tests demonstrate stalled writes, cumulative multipart delay, stalled reads and trickle-then-stall reads terminating within the test tolerance, with the reported spool/storage/metadata/audit state assertions.

However, **the failure-path audit commits remain outside the hard processing deadline**. Both upload and download timeout handlers perform a new database write and `db.commit()` after the processing deadline has already expired, without applying the database lock/statement timeout helper. A blocked database lock can therefore hold the request beyond the 10-second processing budget even though storage I/O was successfully bounded.

This is a narrow remaining C2-I1 contract gap. It does not invalidate the storage deadline implementation or require reworking the successful path.

## 2. Blocking finding

### C2-I1-R3 — Timeout-path failure audit commit is not bounded by the remaining processing budget

**Affected code**
- `impl-snapshot/app/p0c_artifacts.py`: `upload_artifact()` outer `except _ProcessBudgetExceeded`
- `impl-snapshot/app/p0c_artifacts.py`: `download_artifact()` `except _ProcessBudgetExceeded`
- Related helper: `_bound_db_timeouts(db, proc_start)`

**Observed implementation**
1. The normal upload path calls `_bound_db_timeouts(db, proc_start)` before its metadata+audit commit. This is good and should remain.
2. If upload processing exceeds its deadline, the outer `except _ProcessBudgetExceeded` rolls back, performs bounded best-effort object cleanup, then calls `enqueue(..., "process_budget_exceeded"); db.commit()`. It does not call `_bound_db_timeouts(db, proc_start)` before this failure-audit commit.
3. If download verification exceeds its deadline, its `except _ProcessBudgetExceeded` unlinks the spool, enqueues the failure audit, and calls `db.commit()` without applying the same DB lock/statement bound.
4. The normal download success path does call `_bound_db_timeouts(db, proc_start)` before its audit commit, so the gap is specifically the timeout/error path.
5. Current fault-injection tests use an available SQLite database and prove the storage timeout behavior. They do not hold a database write lock during the timeout audit path, so they do not prove the overall request remains bounded when that audit commit blocks.

**Why this blocks acceptance**
The contract's 10-second processing budget includes the audit/commit stage. Once the deadline has expired, a fresh unbounded database commit is still synchronous request work. A storage timeout followed by a contended DB lock can therefore turn a bounded storage operation into an unbounded request. The deadline must cover the failure handling path as well as the success path.

**Required closure**
- Apply a DB timeout bound derived from the same absolute processing deadline before attempting the upload and download timeout-path failure audit commit. Do not grant a fresh full timeout after the original deadline. If the deadline is already exhausted, use the documented minimal/expired-budget behavior and fail closed rather than waiting indefinitely.
- Keep rollback, bounded object cleanup and spool deletion behavior intact.
- Add fault-injection coverage for both paths:
  - hold a competing DB write lock while the upload storage write times out;
  - hold a competing DB write lock while the download storage read times out;
  - assert the HTTP request terminates within the documented deadline plus explicit cleanup tolerance, and assert no partial Artifact metadata/object or leaked spool;
  - assert audit is written exactly once when it can commit within the remaining budget; if it cannot, report the audit failure explicitly without extending the request indefinitely.
- If PostgreSQL lock-timeout behavior is used to support this guarantee, add a focused PG test or keep the PG claim explicitly PARTIAL; do not represent the SQLite lock test as PostgreSQL proof.

This is the sole blocking finding for Revision 3. It is a focused correction, not a request to expand scope.

## 3. Prior C2-I1-R2 assessment

**Storage-I/O deadline mechanism: ACCEPTED as implemented, subject to C2-I1-R3.**

Inspected implementation details:
- `StorageDeadlineExceeded`, `_remaining()`, and deadline-aware storage methods in `app/storage.py`.
- MinIO `_request()` sets connect/read/write/pool timeout to the remaining absolute deadline (capped by configured timeout).
- Multipart create, every part, complete, and post-complete HEAD receive the same absolute deadline.
- LocalStorage streaming methods check the deadline between chunks.
- `_put_bounded()` limits the route's wait and propagates the deadline to the storage worker.
- `_read_bounded()` uses a bounded queue and absolute-deadline wait for download verification.
- Cleanup uses a bounded delete/abort attempt and leaves unresolved late storage effects unreferenced for the reclaim process; upload spool cleanup is in `finally`, and download spool cleanup is performed on timeout/disconnect/send completion.

Fault injection in `tests/test_p0c2_rev3.py` uses a local S3-shaped HTTP server over real sockets and a Uvicorn subprocess:
- stalled multipart part write (6s server stall) returns 503 within <2.5s for a 1s test budget;
- two 0.7s multipart part delays share a 1.2s total deadline;
- download stall before first body byte and trickle-then-stall both return 503 within <2.5s;
- tests assert spool and metadata/storage states and a subsequent normal operation.

Qualification: this is real-HTTP fault injection against an S3-shaped local test server, not a real-MinIO fault-injection run. The report correctly says so. The prior Revision 2 real-MinIO scenario evidence remains limited to the scenario actually demonstrated.

## 4. Other prior findings and evidence

Revision 2's accepted findings C2-I2 through C2-I6 are not reopened by this focused revision. The delivery report states they were not redone; the prior review evidence remains the basis for their accepted status.

Revision 3 evidence inspected:
- `evidence/p0c2_rev3_matrix.txt`: **48 passed** in 75.43s.
- `evidence/p0c2_rev3_full_suite.txt`: **324 passed, 6 skipped** in 119.59s; PostgreSQL integration remains separately gated.
- `evidence/p0c2_rev3_tests.txt`: records the focused real-HTTP fault-injection suite and status qualifications.
- `evidence/MANIFEST_P0C2_REV3.sha256`: snapshot manifest present; snapshot includes the Revision 3 source and test files.

CI checked independently for fixed delivery commit `c3086db94d6214d7ffed1b78eb1c310e7e4968fe`:
- GitHub push workflow runs: **0**
- Combined status entries: **0**
- CI verdict: **BLOCKED**, not PASS.

PostgreSQL remains **PARTIAL**. This focused Revision 3 did not re-run PG scenarios, and the new deadline tests use SQLite + real HTTP. Real MinIO Revision 2 evidence remains as previously qualified; Revision 3 does not claim its local S3-shaped fault server is real MinIO.

No production deployment or production migration 008 was performed or authorized by this review.

## 5. Scope and authorization

- **REVISE** applies only to non-production P0-C2 implementation acceptance.
- A focused Revision 4 correcting C2-I1-R3 is within the existing non-production implementation scope.
- Retain the accepted storage deadline implementation and all previously accepted Revision 2 behavior; do not broaden or redo unrelated areas.
- Production migration 008, production deployment, and production database operations remain **not authorized**.
- Do not start R11, M2-1B, Provider onboarding, or unrelated phases.
- Return a new fixed delivery SHA and stop for independent review.
