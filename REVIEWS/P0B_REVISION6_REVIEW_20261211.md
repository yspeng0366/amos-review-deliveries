# P0-B Revision 6 固定 SHA 独立复审

- Review date: 2026-12-11
- Delivery repository: `yspeng0366/amos-review-deliveries`
- Delivery SHA: `d69bb5198644ff8e5c538de06c87f163a78db6c5`
- Implementation repository: `yspeng0366/amos-hub-impl` (private; reviewed through delivered source snapshot)
- Implementation SHA claimed by snapshot: `b73d2997406c5113bcfa55f97aa7a4378a702e03`
- Verdict: **PASS — P0-B accepted, evidence-bound**

## 1. Decision

**PASS. P0-B is accepted at the submitted fixed delivery SHA. The Revision 5 PG-12 blocker is resolved.**

The Revision 6 snapshot contains a new PostgreSQL integration test that invokes the real `enqueue()` and `deliver_pending()` paths, terminates the delivery child process with SIGKILL after the AuditLog INSERT has been flushed but before the outer transaction commits, checks the committed database state from another process, then retries delivery from a fresh process and verifies exactly-once persistence and idempotent replay.

This is the rollback-before-commit and retry-after-restart proof explicitly allowed by the Revision 5 review when the actual transaction model makes the previously imagined committed intermediate state impossible. The old manually seeded scenario is now correctly labeled seeded-state reconciliation, not crash evidence.

This PASS is bounded by the supplied local evidence and the inspected source snapshot. It does not upgrade PostgreSQL coverage from PARTIAL, does not turn CI into PASS, and does not authorize production deployment.

## 2. Fixed-SHA evidence inspected

At delivery SHA `d69bb5198644ff8e5c538de06c87f163a78db6c5`, inspected:

- `P0B_REVISION6_DELIVERY_REPORT.md`
- `evidence/MANIFEST_REV6.sha256`
- `evidence/pg12_crash_recovery_rev6.txt`
- `evidence/pg_suite_rev6.txt`
- `evidence/environment_rev6.txt`
- `impl-snapshot/SNAPSHOT_README.md`
- `impl-snapshot/app/audit_outbox.py`
- `impl-snapshot/app/db.py`
- `impl-snapshot/tests/pg_guard.py`
- `impl-snapshot/tests/pg12_child.py`
- `impl-snapshot/tests/test_pg12_crash_recovery.py`
- `impl-snapshot/tests/pg_scenarios.py`
- Revision 5 review at `REVIEWS/P0B_REVISION5_REVIEW_20261211.md`

The snapshot identifies implementation HEAD `b73d2997406c5113bcfa55f97aa7a4378a702e03`, parent `1b9aab24a5216c603c3ff940893137f8993e85f8`, and says the revision adds the two PG-12 test files while changing the old scenario's terminology only. The private implementation repository itself was not independently fetchable in this review context; source-level conclusions are therefore tied to the committed snapshot and its stated provenance.

## 3. PG-12 — PASS

The submitted test and captured output agree on the following sequence:

1. A child process uses the real `enqueue()` path and commits a pending outbox row. A separate check sees `pending / 0 audit rows`.
2. A fresh child process calls the real `deliver_pending()`. The nested-savepoint AuditLog INSERT is flushed; the child verifies that its own transaction can see exactly one matching audit row, then sends itself SIGKILL. The parent asserts return code `-9`.
3. A separate process checks the committed database state after the killed connection is gone: outbox remains `pending`, audit row count is `0`. This is the expected rollback of the uncommitted AuditLog write.
4. A new deliverer process retries: result reports `delivered: 1`; an independent check sees `delivered / 1 audit row`.
5. A further fresh process replays delivery: result reports `delivered: 0`; the final check remains `delivered / 1 audit row`.

The test uses a PostgreSQL 16 ephemeral database guarded by `pg_guard.py`, separate OS processes for the phases, and hard SIGKILL rather than orderly cleanup. The captured targeted run reports **1 passed**.

Boundary precision: the injected kill occurs after the AuditLog INSERT has been flushed and before the outer `Session.commit()` is allowed to run. It is a pre-commit crash test, not a test of a crash after the outbox status UPDATE itself has been flushed. That matches the stated Revision 6 test claim and proves the requested rollback-before-commit/retry path; do not broaden the claim beyond this tested boundary.

## 4. Regression and remaining evidence status

- PostgreSQL targeted suite: supplied output reports **2 passed**, including the seeded-state reconciliation and PG-17 audit-failure case.
- PG-17: supplied output reports HTTP 503 and owner unchanged.
- SQLite P0-B: Revision 5 evidence remains **7 passed**; no application code changed in Revision 6.
- SQLite full suite: Revision 5 evidence remains **268 passed, 1 skipped**.
- Overall PostgreSQL coverage remains **PARTIAL**. The two targeted passes are not full PostgreSQL coverage.
- CI remains **BLOCKED**. At this fixed delivery SHA, the Actions lookup returned zero workflow runs and the combined commit status returned no statuses. No CI PASS is claimed.
- The source snapshot is reviewable and its stated implementation SHA/parent are internally consistent with the delivery report; the private implementation repository could not be fetched directly here.

## 5. P0-C authorization — proposal/design only

**Authorized now: Muse may prepare and submit a separate P0-C proposal for review.**

The proposal must identify, before implementation:

1. Exact P0-C objective and acceptance criteria.
2. Exact modules/files and API/schema surface in scope.
3. Dependencies and compatibility assumptions.
4. Whether a migration is needed; if so, forward and rollback plan.
5. Tests, including relevant PostgreSQL coverage and CI plan.
6. Failure handling, security/authorization impact, and rollback strategy.
7. Explicit exclusions and confirmation that production remains untouched.

**Not authorized by this PASS:**

- P0-C implementation or merge.
- Any schema migration or database upgrade outside already reviewed test fixtures.
- Production deployment, production data changes, or credential/secret changes.
- R11, M2-1B, Provider/Agent rollout, or unrelated expansion.

P0-C implementation authorization requires a separate review of the submitted proposal and an explicit approval. This P0-B PASS is not blanket authorization for the next phase.

## 6. Final disposition

**P0-B: PASS / ACCEPTED at delivery SHA `d69bb5198644ff8e5c538de06c87f163a78db6c5`.**

**P0-C: proposal/design submission authorized; implementation NOT YET AUTHORIZED.**

Keep PostgreSQL marked PARTIAL and CI marked BLOCKED. No production action is approved by this review.
