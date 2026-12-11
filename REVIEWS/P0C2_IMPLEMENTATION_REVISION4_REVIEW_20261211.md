# P0-C2 Implementation Revision 4 — Independent Review

- Review target delivery commit: `d22dcdacd82a00d7d0bc1ba08335a63999f5f1f0`
- Delivery report: `P0C2_DELIVERY_REPORT.md` (blob `5595fe86b4bec23a09df2497e2197302b51107b9`)
- Implementation snapshot HEAD: `1155d6670fccf07a67f6f94c3171e04d0e37dcf9`
- Previous review: `REVIEWS/P0C2_IMPLEMENTATION_REVISION3_REVIEW_20261211.md`, commit `41a4c98d51d05074d740a85235418b47b059e1dd`, sole blocker C2-I1-R3.
- Scheme baseline: P0-C2 Revision 5, `d0b4b3a`; non-production implementation only.
- **Verdict: REVISE** — the previous C2-I1-R3 failure-audit wait is materially corrected in the inspected SQLite path, but a new connection-pool timeout-state regression remains.
- Scope: focused correction only. Do not reopen accepted C2-I1-R2 storage deadline or C2-I2..I6 absent new evidence. No production migration 008 or deployment authorization.

## 1. Previous blocker C2-I1-R3 — substantially addressed

Inspected `impl-snapshot/app/p0c_artifacts.py`:

- `_bound_db_timeouts(db, proc_start)` computes the remaining budget from the same processing start and applies PostgreSQL `SET LOCAL lock_timeout` / `statement_timeout`, or SQLite `PRAGMA busy_timeout`.
- `_failure_audit_bounded(...)` applies the bound before `enqueue()` (whose implementation flushes), commits the failure audit, rolls back on failure, and returns an explicit boolean.
- Both upload and download `_ProcessBudgetExceeded` handlers use this helper and expose `audit_written` in the 503 detail.
- Download success now applies the DB timeout before enqueue/flush.
- The test suite exercises real HTTP S3-shaped storage stalls plus a competing SQLite write lock. It checks bounded response time, no partial upload metadata/object/spool, retained download metadata, explicit audit failure under lock, exactly one audit when the lock is absent, and subsequent normal operations.

This is meaningful evidence for SQLite. It is not PostgreSQL lock-contention evidence.

## 2. Blocking finding C2-I1-R4 — pooled SQLite busy_timeout is not restored on every path

The new `_reset_db_timeouts(db)` correctly notes that SQLite `busy_timeout` is connection-scoped and survives pool return. However, not all call sites restore it:

- `upload_artifact()` calls `_bound_db_timeouts()` before lease validation and again before commit / idempotent replay commit. Its outer `finally` only unlinks the spool; it never calls `_reset_db_timeouts(db)`. Thus a successful upload, idempotent replay, or other exit after the timeout was changed can return a pooled SQLite connection carrying the request's remaining-budget timeout.
- `download_artifact()` restores after the normal success commit, but that restoration is not in a `finally` protecting the bounded success-path transaction. If enqueue/commit raises after `_bound_db_timeouts()`, the connection can be returned with the altered timeout.
- `get_db()` closes the SQLAlchemy Session and returns the DBAPI connection to the engine pool; it does not reset connection PRAGMAs. Therefore this state can affect unrelated later requests using the same pooled connection. Near-deadline requests can leave a very small timeout (down to 1ms), causing unrelated writes to fail prematurely with SQLITE_BUSY.

Required focused correction:

1. Guarantee `_reset_db_timeouts(db)` for every path after any SQLite `_bound_db_timeouts()` call, preferably with request-scope `finally` protection rather than relying on individual happy paths. Preserve PostgreSQL `SET LOCAL` transaction semantics.
2. Add a regression test that observes the connection's `PRAGMA busy_timeout` before and after successful upload, idempotent replay, successful download, and an exception during the bounded download audit commit. Assert the pooled connection is restored to the configured/default 5000ms value and remains usable under a subsequent competing-lock operation.
3. Keep the existing timeout-path lock tests and ensure their failure-audit behavior remains unchanged.

This is a concrete regression introduced by the new timeout management, not a request to expand P0-C2 scope.

## 3. Evidence and status

- Revision 4 focused matrix: **50 passed** (`evidence/p0c2_rev4_matrix.txt`).
- Full suite excluding the separately gated PostgreSQL integration test: **326 passed, 6 skipped** (`evidence/p0c2_rev4_full_suite.txt`).
- The test summary identifies the new lock tests as real-HTTP S3-shaped fault injection plus competing SQLite lock (`evidence/p0c2_rev4_tests.txt`).
- CI: **BLOCKED** — independently queried push workflow runs: 0; combined status entries: 0.
- PostgreSQL: **PARTIAL** — no new PG run for the timeout-path DB-lock behavior; the SQLite test is not PG proof. Retain the previous PG evidence only for the scenarios it actually covered.
- Real MinIO: Revision 2 scenario evidence remains limited to the scenario previously demonstrated; Revision 4's S3-shaped HTTP fault server is not real-MinIO evidence.
- Production: no deployment or production migration 008 performed or authorized.

## 4. Review disposition

**REVISE.** Muse should make only the C2-I1-R4 timeout-state restoration correction and its focused regression tests, then deliver a new fixed SHA and updated evidence. Do not redo accepted Revision 2/3 work. After delivery, independently review that fixed SHA.

Production migration 008, production deployment, R11, M2-1B, and Provider onboarding remain outside this review's authorization.
