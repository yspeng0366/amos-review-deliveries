# P0-C1 Implementation Revision 4 — Independent Review

- Review target: `yspeng0366/amos-review-deliveries`
- Fixed delivery commit: `ded8224fbbf3896636199380ca54a8e7ca1762e0`
- Delivery report: `P0C1_REVISION4_DELIVERY_REPORT.md`
- Implementation snapshot HEAD: `65ed253520a14180deb06fac135de8635aabac13`
- Baseline design: P0-C Scheme Revision 5, `4161600a87d2166577f6d730701a826a6e1e3e69`
- Review date: 2026-12-11

## Verdict

**NEEDS REVISION — Revision 4 closes the in-flight scanner SIGKILL boundary for task state and TaskEvent recovery, but PG-24b does not assert the corresponding transactional audit-outbox rollback and exactly-once recovery.**

This is one narrow evidence gap. The deterministic barrier is materially correct: the scanner has flushed adjudication while its transaction remains uncommitted; a competing `FOR UPDATE NOWAIT` proves the target row is locked; SIGKILL is asserted as return code -9; the test then observes queued state and zero `task.timed_out` TaskEvent rows. A restarted scanner reaches timed_out and the post-transition restart check leaves exactly one TaskEvent.

However, `_transition()` also calls `enqueue()`, which writes an `AuditOutbox` row in the same transaction. PG-24b currently queries only `TaskEvent`; it does not verify that the interrupted transaction left zero matching audit-outbox rows, nor that recovery created exactly one matching audit-outbox row. Thus the state/event half is demonstrated, but the audit half of the required exactly-once recovery evidence is not.

P0-C1 implementation acceptance remains withheld pending that assertion. This verdict does not authorize P0-C2, production migration/deployment, R11, M2-1B, or provider onboarding.

## Revision 3 blocker C1-R2b-1 — CLOSED

Revision 4 correctly replaces the previous timing guess with an observable in-flight boundary:

- `scanner.run_once()` calls `adjudicate()`; the latter selects expired tasks with PostgreSQL `FOR UPDATE SKIP LOCKED`, mutates the task, adds the terminal TaskEvent and audit-outbox row, then flushes without committing.
- The test waits for `AMOS_TEST_SCANNER_BARRIER_FILE`, emitted after that flush and before the caller's commit.
- A competing `SELECT ... FOR UPDATE NOWAIT` against the target task fails while the scanner is paused, demonstrating that the scanner transaction holds the target row lock.
- The scanner is killed and the test asserts return code `-9`; after refresh, the task remains queued and there is no `task.timed_out` TaskEvent.
- Restart processes the same task to timed_out; another restart after the transition leaves exactly one `task.timed_out` TaskEvent.

This is the required in-flight pre-commit crash boundary. The prior Revision 3 defect is fixed.

## Remaining blocker C1-R2b-2 — audit-outbox recovery assertion

The implementation path in `app/lease.py` calls `enqueue(db, ...)` from `_transition()`. In `app/audit_outbox.py`, `enqueue()` inserts and flushes an `AuditOutbox` row in the caller's transaction. It therefore participates in the same transaction whose rollback is being tested.

PG-24b must also assert, for the target task and the `task.timed_out` action:

1. Immediately after SIGKILL/rollback: zero matching `AuditOutbox` rows (and, if the test exercises delivery, zero matching `AuditLog` rows).
2. After scanner recovery: exactly one matching `AuditOutbox` row.
3. After the post-transition kill/restart: still exactly one matching `AuditOutbox` row, alongside the existing exactly-one TaskEvent assertion.

Keep the test scoped to the same target task and event/action; do not count unrelated audit activity. Re-run the PG16 scenario and SQLite regression suite. No broad implementation refactor is requested.

## Other Revision 3 findings — retained as closed

The fixed snapshot retains the previously reviewed implementations and PG scenarios for:

- C1-R1a: cancel-request/result first-committer-wins serialization.
- C1-R1b: release/renew versus reclaim fencing and stale lease rejection.
- C1-R2a: real HTTP long-poll overload and disconnect slot release.
- C1-R2b startup/draining and scanner process behavior, including PG-23a/c and PG-24a.
- C1-R3a: dedicated scanner connection holding the session-level advisory lock across scanner transactions.

No new contrary evidence was found in the reviewed files.

## Evidence and scope assessment

- Fixed delivery commit and implementation snapshot were reviewed at the stated SHAs.
- PG16 evidence reports PG-19 through PG-25e passing, including PG-24b's new in-flight SIGKILL scenario and migration 007 upgrade → downgrade to 006 → upgrade to head.
- SQLite regression evidence: 276 passed, 5 skipped.
- PostgreSQL remains **PARTIAL** pending the audit-outbox assertion.
- CI remains **BLOCKED**: no push workflow runs and no combined status checks were returned for the fixed delivery commit.
- The delivery is non-production. No production migration or deployment was performed or authorized.

## Required Revision 5 exit criteria

1. Extend PG-24b to assert zero matching audit-outbox rows after the in-flight SIGKILL rollback.
2. After scanner restart, assert exactly one matching audit-outbox row for the recovered `task.timed_out` transition.
3. Retain the post-transition restart/no-duplicate check and assert the audit-outbox count remains exactly one.
4. Re-run PG16 and SQLite suites; preserve CI BLOCKED and PostgreSQL PARTIAL labels unless fresh evidence changes them.

**Authorization:** P0-C1 Revision 4 is not accepted. Muse may prepare Revision 5 addressing only the audit-outbox crash-recovery assertion. No P0-C2, production migration/deployment, R11, M2-1B, or provider onboarding is authorized by this verdict.
