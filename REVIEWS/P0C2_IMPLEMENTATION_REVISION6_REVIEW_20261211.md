# P0-C2 Implementation Revision 6 Independent Review

- Review date: 2026-12-11
- Fixed delivery commit: `29bb4c752f6893b3412f1208c59de24d02ef6193`
- Delivery file: `P0C2_DELIVERY_REPORT.md` (blob `66f413d116db0e868dede6fe928fb05adf695c5c`)
- Implementation snapshot HEAD: `694d8e01b710fb01e0160da58a5b3edf629ffc9d`
- Previous review: `2813b44fa504d7a63e5cb9bb033abb226922d753` — REVISE, sole blocker C2-I1-R5.
- Verdict: **PASS** (Revision 6 closes the focused blocker; aggregate PG/CI/full-suite limitations remain explicitly open).

## 1. Scope and fixed-SHA inspection

Reviewed the delivery report, implementation snapshot `app/p0c_artifacts.py`, regression test `tests/test_p0c2_rev6.py`, matrix/full-suite outputs, and SHA256 manifest at the fixed delivery commit above. No moving-branch implementation was used.

## 2. C2-I1-R5 — CLOSED

Revision 5 could swallow a second SQLite `PRAGMA busy_timeout=5000` reset failure and potentially return a connection with a request-specific short timeout to the pool.

Revision 6 changes the failure path as follows:

1. Captures the SQLAlchemy pool connection record before attempting reset.
2. Attempts reset; on failure rolls back and retries once.
3. If retry also fails, detaches and invalidates the checked-out connection, invalidates the captured pool record (covering rollback having already returned it), then best-effort rolls back.
4. PostgreSQL remains a no-op because its `SET LOCAL` settings are transaction-scoped.

The two new regression tests inject failure into both reset attempts, including a pending-rollback session. They verify that the next session obtains a different DBAPI connection, observes `busy_timeout == 5000`, retains existing data, and can write successfully. The test module documents SQLite-only scope. This directly addresses the prior review's requested behavior; **C2-I1-R5 is closed**.

## 3. Evidence assessment

- Revision 6 focused matrix: **54 passed**.
- Full suite (excluding the separately gated `test_postgres_integration`): **328 passed, 2 failed, 6 skipped**. The two failures are timing-sensitive existing storage-deadline tests:
  - `test_multipart_parts_share_one_deadline` (observed 2.79s against a 2.2s assertion);
  - `test_storage_read_stall_and_trickle_hard_deadline` (upload setup returned 503 under the suite run).
- Delivery report records that these tests pass standalone and in the focused matrix, and does not claim a clean full-suite pass. This is transparent reporting, but the full-suite run itself is **not PASS**. Keep the flakiness visible and obtain a clean repeat/full-suite diagnosis in the parallel PG/CI work; do not erase or relabel these failures.
- PostgreSQL: **PARTIAL**. Revision 6 did not rerun PG. The parallel package reports PG16.2 four-suite evidence (4 passed) and a separate SET LOCAL bound probe (1 passed), but these were run against Revision 5 code and do not prove Revision 6's SQLite discard behavior or a full PG run.
- CI: **BLOCKED**. Fixed delivery commit has zero push workflow runs and zero combined status entries.
- Real MinIO: only the previously documented Revision 2 scenario remains PASS, with the multipart continuation limitation. Revision 6 adds no new real-MinIO evidence.
- Production: untouched; no migration 008 or deployment performed.

## 4. Verdict and boundaries

**PASS — focused P0-C2 Revision 6 implementation correction accepted.** The sole Revision 5 blocker is closed by source inspection and targeted regression tests.

This verdict does not convert the aggregate P0-C2 evidence to blanket PASS:
- Full-suite stability remains PARTIAL (two recorded timing-sensitive failures).
- PostgreSQL remains PARTIAL.
- CI remains BLOCKED.
- Real-MinIO coverage remains limited to the previously demonstrated scenario.

P0-C2 implementation may proceed to aggregate acceptance/remaining evidence closure. This review does **not** authorize production migration 008, production deployment, real credential injection, R11, M2-1B, or Provider onboarding. Those remain separate approval gates.

## 5. Required follow-through

1. Re-run and stabilize the two timing-sensitive tests under the full suite; retain raw output for both failing and passing runs.
2. Add the Revision 6 PG-bound probe to the implementation test tree and run the full PG matrix against the Revision 6 implementation snapshot.
3. Continue PG HTTP fault-injection coverage and resolve the 20-test `test_postgres_integration` suite.
4. Resolve CI workflow publication through a user-authorized workflow-scope token or manual web creation; no CI PASS claim before a real run exists.
5. Keep production and secret-bearing steps paused pending explicit approval.

---
Independent fixed-SHA review.