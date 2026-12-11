# P0-C2 Implementation Revision 5 — Independent Review

- Review target delivery commit: `a2e2a9e1fb3e77d730824c701c6bc0b5c55eac82`
- Delivery report blob: `2c688afb0cb700c7fd61d902a8e863a27200fda4`
- Implementation snapshot HEAD: `6d05db2ba7fdec238b0fd5a2bee3c05b250bd1c2`
- Previous review: `REVIEWS/P0C2_IMPLEMENTATION_REVISION4_REVIEW_20261211.md`, commit `9ea8454abdb7701343d5d815da5bb51928bf6ef7`, sole blocker C2-I1-R4.
- Scheme baseline: P0-C2 Revision 5, `d0b4b3a`; non-production implementation scope only.
- **Verdict: REVISE** — the main pooled SQLite timeout restoration paths are corrected and covered, but the reset helper can silently fail and still return a potentially poisoned connection to the pool.
- No production migration 008 or production deployment authorization.

## 1. Previous blocker C2-I1-R4 — substantially addressed

Inspected fixed snapshot `impl-snapshot/app/p0c_artifacts.py`:

- Upload's outer `finally` now invokes `_reset_db_timeouts(db)` on all endpoint exits after the processing timeout has been applied.
- Download's bounded success audit path now has a `finally` reset; enqueue/commit exceptions roll back, remove the spool, and return `503 audit_unavailable`.
- PostgreSQL correctly remains a no-op in the reset helper because `SET LOCAL` is transaction-scoped.
- Added regression tests observe `PRAGMA busy_timeout == 5000` after successful upload, idempotent replay, successful download, and an injected download-audit enqueue exception. A file-backed SQLite competing-lock test checks a subsequent write waits rather than failing fast.
- The previous timeout-path audit lock tests remain in the matrix.

This closes the ordinary success/exception-path pool contamination demonstrated by Revision 4. Do not redo this accepted work.

## 2. Blocking finding C2-I1-R5 — reset failure is swallowed without invalidating the connection

In `_reset_db_timeouts(db)`, both attempts to restore SQLite's `PRAGMA busy_timeout = 5000` are wrapped in exception handlers. If the initial PRAGMA fails, the helper rolls back and retries; if that retry also fails, it executes `pass` and returns normally.

That behavior does not guarantee restoration. The Session's later dependency cleanup can return its DBAPI connection to the SQLAlchemy pool. If rollback/retry failed while the connection remains poolable, the connection may retain the request-specific low `busy_timeout` (potentially 1ms), recreating the exact cross-request failure mode this revision is intended to eliminate. A reset failure must not be silently treated as success.

Required focused correction:

1. If reset still fails after rollback/retry, invalidate/discard the underlying SQLAlchemy connection (for example, use the Session/connection invalidation API appropriate to the current transaction state) so it cannot be returned to the pool with stale PRAGMA state. Do not mask the failure by returning the connection as healthy.
2. Add a focused regression test that injects failure into both reset attempts and proves the affected DBAPI connection is invalidated/discarded; the next request must obtain a fresh connection with `busy_timeout=5000` and remain usable.
3. Keep the existing successful-reset tests and C2-I1-R3 bounded failure-audit tests passing. Do not broaden scope or repeat accepted storage/MinIO work.

## 3. Evidence and status

- Revision 5 focused matrix: **52 passed** (`evidence/p0c2_rev5_matrix.txt`).
- Full suite excluding separately gated PostgreSQL integration: **328 passed, 6 skipped** (`evidence/p0c2_rev5_full_suite.txt`).
- CI: **BLOCKED** — independently queried push workflow runs: 0; combined status entries: 0.
- PostgreSQL: **PARTIAL** — no new PG run in this focused revision. SQLite PRAGMA/pool tests are not PostgreSQL proof; retain Revision 2 PG evidence only for the scenarios actually covered.
- Real MinIO: Revision 2 evidence remains limited to the scenario demonstrated; Revision 5 uses SQLite/TestClient and local-storage subprocess tests, not real-MinIO fault injection.
- Production: untouched; no migration 008 or deployment performed/authorized.

## 4. Review disposition

**REVISE.** Muse should make only the C2-I1-R5 reset-failure connection-discard correction and its focused test, then deliver a new fixed SHA and evidence. The normal reset behavior and all earlier accepted work should remain unchanged.

Production migration 008, production deployment, R11, M2-1B, and Provider onboarding remain outside this review's authorization.
