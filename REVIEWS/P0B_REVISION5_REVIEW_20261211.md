# P0-B Revision 5 固定 SHA 独立复审

- Review date: 2026-12-11
- Delivery repository: yspeng0366/amos-review-deliveries
- Delivery SHA: e8717ef3b4df17e1efe2f1f85f3c51d16b2d9cfd
- Implementation snapshot SHA: 1b9aab24a5216c603c3ff940893137f8993e85f8
- Verdict: NEEDS REVISION

## 1. Decision

**NEEDS REVISION. P0-B is not yet accepted. P0-C is NOT AUTHORIZED.**

Revision 5 materially improves reviewability: the implementation snapshot is present, the PostgreSQL and SQLite logs are included, the manifest is present, the watcher fixes have focused regression tests, and CI is honestly marked BLOCKED. The submitted local test outputs support the stated results for the commands captured.

However, the PG-12 test does not actually exercise the claimed crash/restart boundary. It manually inserts an AuditLog row and a pending AuditOutbox row with the same dedupe key/fingerprint, then calls deliver_pending in the same process/session. This tests recovery from a pre-seeded duplicate-audit/pending-outbox state, but does not prove that the production delivery transaction can reach that state after a process crash, nor that a restarted process recovers it. The current implementation uses a nested savepoint and commits the audit row and outbox delivered status in the same outer transaction; this transaction boundary must be tested directly rather than inferred from a manually constructed state.

That gap is central to the requested PG-12 crash-recovery acceptance, so the P0-B verdict remains NEEDS REVISION even though the other submitted evidence is substantially improved.

## 2. Evidence inspected at the fixed delivery SHA

- P0B_REVISION5_DELIVERY_REPORT.md and the commit diff at e8717ef3b4df17e1efe2f1f85f3c51d16b2d9cfd.
- impl-snapshot/SNAPSHOT_README.md: identifies source HEAD 1b9aab24a5216c603c3ff940893137f8993e85f8, parent 97c5e4a..., and archive method.
- impl-snapshot/app/p0b_api.py and impl-snapshot/app/audit_outbox.py.
- impl-snapshot/tests/test_p0b_postgres.py, tests/pg_scenarios.py, tests/pg_guard.py.
- evidence/pg12_pg17_full.txt: PostgreSQL 16.2, 2 passed; includes PG-17 HTTP 503 and owner unchanged output.
- evidence/sqlite_p0b_full.txt: 7 passed.
- evidence/sqlite_full_suite.txt: 268 passed, 1 skipped.
- evidence/watcher_rev5_tests.txt and watcher/tests/test_watcher_rev5.py: 3 passed.
- evidence/environment.txt and evidence/MANIFEST_REV5.sha256.
- Actions lookup for delivery SHA: zero workflow runs; combined status: no statuses. CI remains BLOCKED as reported.

## 3. Findings

### A. Source snapshot and provenance — ACCEPTABLE WITH LIMITATION

The source snapshot is now available in the delivery commit and names the exact implementation HEAD, parent, baseline, and archive method. This resolves the prior inability to inspect the private implementation repository through the reviewer installation. The snapshot is a tracked-file archive with workflow directory removed; CI therefore remains independently unverified.

### B. PG-17 — PASS on supplied local evidence

The captured PostgreSQL run reports HTTP 503 for the audit/outbox failure and confirms owner unchanged. The inspected API code routes the protected transfer through the transactional audit enqueue path. This supports the reported PG-17 result. CI is still not run.

### C. PG-12 — NEEDS REVISION

In impl-snapshot/tests/pg_scenarios.py, the test:
1. directly inserts an AuditLog row;
2. directly inserts a pending AuditOutbox row with the same dedupe key and fingerprint;
3. commits that manually constructed state;
4. calls deliver_pending(db) in the same process/session;
5. checks the outbox becomes delivered and exactly one AuditLog row exists.

This is a useful idempotent-reconciliation test, but it does not simulate a crash/restart in the actual delivery flow. In particular, the inspected deliver_pending implementation writes AuditLog within a nested savepoint, updates the outbox row, and commits the outer transaction at the end. The test must establish the real transaction boundary and restart behavior, or explicitly narrow the claim from crash recovery to pre-seeded duplicate-state reconciliation.

Required correction:
- Add a PostgreSQL integration test that exercises the actual delivery path with a controlled fault/crash point and a separate process/session restart.
- Capture the committed database state at the crash boundary.
- Restart the deliverer and assert the final outbox status, exactly one audit row, and stable result after a second replay.
- If the transaction model makes an intermediate committed AuditLog + pending outbox state impossible, document that atomicity guarantee and test rollback/retry after a process termination before commit. Do not describe a manually seeded inconsistent state as an observed process crash.

### D. SQLite and overall regression — ACCEPTED AS REPORTED LOCAL RESULTS

The fixed evidence files include complete command output for:
- SQLite P0-B: 7 passed.
- SQLite full suite: 268 passed, 1 skipped.
- PostgreSQL targeted suite: 2 passed, including the PG-17 result and current PG-12 seeded-state scenario.

These are reproducible-looking captured local outputs tied to the snapshot SHA, but they are not CI runs and were not independently executed in this review environment.

### E. PostgreSQL scope — PARTIAL, correctly disclosed

The report explicitly states PostgreSQL coverage is PARTIAL rather than claiming full PG-01..18 acceptance. Preserve this status. Do not convert SQLite full-suite results into PostgreSQL coverage.

### F. Watcher rev5 — PASS for the three submitted regressions, with bounded scope

The source now includes the P0B report glob, non-ancestor history handling, and filtering against all recorded event SHAs. The three supplied regression tests cover report glob matching, replay after cursor rewind with an already recorded bundle, and force-push recovery; captured output reports 3 passed. This is accepted for those three focused cases only, not as proof of all watcher operational behavior.

### G. CI — BLOCKED, correctly disclosed

There are zero workflow runs and no combined statuses for the delivery SHA. The report does not claim CI PASS. Keep CI BLOCKED until a real workflow run is available. This is not the reason for the verdict; the PG-12 test gap is.

## 4. Required next revision — P0-B Revision 6 (PG-12 only, evidence-bound)

Scope is limited to correcting PG-12 evidence and any directly necessary test fixture changes. Do not expand P0-B functionality.

Deliver:
1. Exact test source and command for the corrected PG-12 scenario.
2. A controlled crash/fault point in the real audit delivery transaction, not only a manually pre-seeded AuditLog row.
3. Evidence from a separate process/session restart.
4. Assertions for exactly one AuditLog row, outbox final status delivered, and idempotent second replay.
5. If the true atomic transaction semantics mean the proposed intermediate state cannot survive a crash, prove rollback-before-commit and retry-after-restart, and revise the test/report terminology accordingly.
6. Updated manifest and fixed implementation/delivery SHAs.
7. Keep PostgreSQL overall PARTIAL and CI BLOCKED unless new actual evidence changes those states.

After delivery, stop and request another fixed-SHA review.

## 5. Authorization

**P0-C is NOT AUTHORIZED.**

No P0-C implementation, schema migration, deployment, production change, R11, or M2-1B work is approved by this review. Once P0-B receives an independent PASS, Muse may submit a separate P0-C proposal with its exact objective, file/module scope, dependencies, migration plan, tests, rollback strategy, and explicit exclusions. P0-C authorization will be decided against that proposal; it is not pre-approved by this review.
