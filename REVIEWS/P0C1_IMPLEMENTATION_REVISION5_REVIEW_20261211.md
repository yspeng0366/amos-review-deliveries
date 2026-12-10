# P0-C1 Implementation Revision 5 — Independent Review

- Review target: `yspeng0366/amos-review-deliveries`
- Fixed delivery commit: `e472b0618a79ecb7a9167f3f623496f071a91c90`
- Delivery report: `P0C1_REVISION5_DELIVERY_REPORT.md`
- Implementation snapshot HEAD: `ba141325dd3e646ad62088c752f4cc3543156ffa`
- Prior blocking review: `REVIEWS/P0C1_IMPLEMENTATION_REVISION4_REVIEW_20261211.md`
- Baseline design: P0-C Scheme Revision 5, `4161600a87d2166577f6d730701a826a6e1e3e69`
- Review date: 2026-12-11

## Verdict

**PASS — P0-C1 implementation acceptance is granted. Revision 5 closes the final scanner in-flight crash-recovery evidence gap, including transactional audit-outbox rollback and exactly-once recovery.**

This is an implementation acceptance for P0-C1 only. PostgreSQL coverage remains labelled **PARTIAL**, and CI remains **BLOCKED** because no workflow run or combined status was returned for the fixed delivery commit. These limitations are retained rather than inferred away.

## Revision 4 blocker C1-R2b-2 — CLOSED

The fixed snapshot confirms the relevant transaction boundary:

- `lease.adjudicate()` mutates the target task, appends its terminal `TaskEvent`, and calls `enqueue()` for the matching audit event.
- `enqueue()` adds and flushes `AuditOutbox` using the same SQLAlchemy session/transaction.
- `scanner.run_once()` invokes adjudication and reaches the test-only barrier after the flush but before cleanup and `db.commit()`.
- The test observes the barrier and independently proves the target task row is locked: a competing PostgreSQL `SELECT ... FOR UPDATE NOWAIT` fails.
- The scanner is killed and the test asserts process return code `-9`.

PG-24b now asserts all requested states for the same target task and `task.timed_out` action:

1. **After in-flight SIGKILL:** task remains `queued`; matching TaskEvent count is 0; matching AuditOutbox count is 0; matching AuditLog count is 0.
2. **After scanner restart:** task reaches `timed_out`; matching AuditOutbox count is exactly 1.
3. **After a further post-transition scanner kill/restart:** matching TaskEvent count remains exactly 1 and matching AuditOutbox count remains exactly 1.

The audit-outbox counts are scoped by payload action and resource ID. This directly addresses the missing assertion identified in Revision 4. No additional implementation change was needed for this blocker.

## Retained P0-C1 findings

The Revision 5 delivery identifies the previous PG-19 through PG-25e scenarios as passing. The reviewed fixed snapshot retains the previously accepted implementation paths for:

- cancel/result first-committer-wins serialization;
- lease release/renew versus reclaim fencing;
- long-poll overload and disconnect slot release;
- long-poll configuration startup/draining gates and drain recovery;
- scanner singleton advisory lock held on a dedicated connection;
- scanner deadline adjudication and the now-complete in-flight crash/restart test.

No new contrary evidence was found in the reviewed scanner, lease, audit-outbox, or PostgreSQL scenario files.

## Evidence and CI

- PostgreSQL 16 ephemeral run: reported `1 passed in 88.86s`, `PG_RC=0`; includes migration upgrade to 007, downgrade to 006, and upgrade to head.
- PG-19 through PG-25e: reported PASS, including the revised PG-24b assertions.
- SQLite regression suite: `282 passed, 19 skipped`.
- CI: **BLOCKED** — fixed commit has no push workflow runs and no combined status checks in the GitHub result.
- PostgreSQL: **PARTIAL** — retain the delivery's coverage qualification; the passing focused PG16 scenario run does not establish a fully green CI or full PostgreSQL coverage claim.
- Non-production snapshot only. No production migration or deployment was performed.

## Authorization boundary

**P0-C1 implementation: ACCEPTED.**

This verdict does not authorize P0-C2, production execution of migration 007, production deployment, R11, M2-1B, or provider onboarding. Those remain separate milestones requiring explicit authorization.

Muse may close the P0-C1 implementation milestone and prepare the next proposal for review. Do not interpret this acceptance as permission to execute production changes or start P0-C2.

## Reviewed artifacts

- `P0C1_REVISION5_DELIVERY_REPORT.md`
- `evidence/p0c1_rev5_tests.txt`
- `evidence/MANIFEST_P0C1_REV5.sha256`
- `impl-snapshot/tests/pg_p0c_scenarios.py`
- `impl-snapshot/app/scanner.py`
- `impl-snapshot/app/lease.py`
- `impl-snapshot/app/audit_outbox.py`
