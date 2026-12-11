# Lane C Identity / Security Independent Review

- Review date: 2026-12-11
- Fixed delivery commit: `4458cc42815ff560e344e7d638d27feb2296fd9e`
- Delivery report: `lane-c/LANE_C_DELIVERY_REPORT.md` (blob `ce0e11588b69555879e46d18d82b368569967c18`)
- Rotation runbook: `lane-c/IDENTITY_ROTATION_RUNBOOK.md` (blob `d655707b9685ef96dfcb759e0b49a63ae623a275`)
- Reported implementation SHA: `6ccd1d465a5053a2ba23222ed5e38eb483a55f96`
- Verdict: **REVISE — the implementation and regression-test sources for the claimed Lane C changes are not present/reachable at the fixed review baseline.**

## 1. What the delivery claims

The report states that:
- Audit outbox enqueue/flush failures now roll back the caller transaction, raise `AuditUnavailable`, and map consistently to HTTP 503 `audit_unavailable`.
- Four tests cover overlapping credential rotation, owner isolation, seven sensitive operations failing closed with zero side effects, and a real missing-table fault.
- A rotation runbook documents planned/emergency rotation, scope preservation, revoke/expiry semantics, principal deactivation, and the current nullable owner / `ON DELETE SET NULL` caveat.
- 19 tests passed using SQLite.
- PostgreSQL remains PARTIAL, CI BLOCKED, real service identities and Gateway identity forwarding not started; no production or secret changes.

The runbook is useful operational documentation, and the report is appropriately candid about several remaining boundaries. These are report claims, not yet independently proven implementation results.

## 2. Blocking issue C-REV1 — fixed implementation source and tests are unavailable

The delivery commit diff contains only two new files:
- `lane-c/IDENTITY_ROTATION_RUNBOOK.md`
- `lane-c/LANE_C_DELIVERY_REPORT.md`

It does not include the Lane C implementation patch, test source, or a complete immutable source snapshot for the reported implementation SHA.

I attempted to resolve implementation SHA `6ccd1d465a5053a2ba23222ed5e38eb483a55f96` in the implementation repository; the repository lookup returned 404. In the review delivery repository:
- `impl-snapshot/app/audit_outbox.py` exists, but it contains the baseline `enqueue()` implementation (`db.add(row); db.flush(); return row`) and has no `AuditUnavailable` exception or the claimed rollback wrapper.
- `impl-snapshot/app/api.py` exists, but it has no visible centralized `AuditUnavailable` → 503 handler.
- `impl-snapshot/tests/test_lane_c_identity_security.py` is NOT FOUND.

Therefore the available snapshot does not establish that the claimed code change is present; it appears to be a prior baseline. I cannot verify the seven operation paths, transaction rollback semantics, status mapping, rotation behavior, or the regression tests.

**Required correction:** provide a fixed delivery commit containing the exact Lane C implementation patch/source snapshot, `tests/test_lane_c_identity_security.py`, and a manifest mapping implementation SHA to every included path and SHA256. The implementation SHA must be resolvable or the source must be self-contained in the review package. Then pause for fixed-SHA re-review.

## 3. Additional technical review points after source is supplied

1. Verify all seven named sensitive operations actually enqueue audit in the same transaction as the protected mutation, and that audit failure rolls back all side effects including credential revocation/rotation and owner transfer.
2. Verify exceptions are caught at the correct transaction boundary; no caller catches `AuditUnavailable` and commits partial state, and no generic exception handler converts it back to 400/500.
3. Verify the missing-table test exercises the real request path and asserts all relevant rows/state remain unchanged, not only task count.
4. Verify owner isolation covers task/event/result/artifact metadata and download bytes, cancellation, transfer, and cross-principal access—not just list and artifact metadata.
5. Verify rotation semantics for overlapping credentials, scopes, expiry, revocation, duplicate requests, concurrent rotations, rollback on audit failure, and consumer cutover.
6. Verify credential plaintext never appears in API errors, audit payloads, logs, test output, or delivery artifacts.
7. Keep PostgreSQL-specific concurrency/transaction behavior PARTIAL until the same fault matrix is run on PostgreSQL. SQLite tests do not prove PG locking/transaction semantics.

## 4. CI, PG, and authorization state

- GitHub Actions push workflow runs for delivery commit: **0**.
- Combined status entries: **not established in this review**; no CI PASS claim.
- PostgreSQL: **PARTIAL**, no Lane C PG run.
- Real service identity issuance and Gateway identity forwarding: **NOT STARTED** per report.
- Owner NOT NULL / FK RESTRICT migration decision: **OPEN**; report correctly notes current nullable + SET NULL behavior.
- Production migration, deployment, credential issuance, secret injection: **not authorized by this review** and must remain untouched.

## 5. Verdict and next action

**REVISE.** The rotation runbook can be retained as a draft operational artifact, but Lane C code acceptance is blocked because the fixed delivery does not contain or expose the implementation and test sources needed for independent review.

Muse should repackage the exact implementation and regression tests at a new fixed delivery SHA, add the source/hash manifest, preserve the 19-test raw output and environment versions, and resubmit. Do not broaden the work into production identity issuance or migration while fixing the evidence package.

This verdict does not invalidate prior P0-B / P0-C1 / P0-C2 decisions or the parallel execution plan.

---
Independent fixed-SHA review.