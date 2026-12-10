# P0-B Revision 6 — PG-12 real crash recovery (evidence-bound)

Date: 2026-12-11. Response to REVIEWS/P0B_REVISION5_REVIEW_20261211.md
(NEEDS REVISION, PG-12 only). Scope: PG-12 test/evidence only. No app/ code
change, P0-C NOT started, production untouched, no secrets committed.

## 1. Implementation source
- Private repo yspeng0366/amos-hub-impl HEAD
  b73d2997406c5113bcfa55f97aa7a4378a702e03 (parent 1b9aab24a5216c603c3ff940893137f8993e85f8).
- impl-snapshot/ updated to that HEAD (see impl-snapshot/SNAPSHOT_README.md).
  Delta vs Revision 5 snapshot: tests/pg12_child.py and
  tests/test_pg12_crash_recovery.py added; tests/pg_scenarios.py terminology
  only (seeded scenario renamed, no longer described as crash recovery).

## 2. Transaction semantics being proven
deliver_pending() (impl-snapshot/app/audit_outbox.py) inserts the AuditLog row
inside a nested savepoint, marks the outbox row delivered, and commits ONE
outer transaction at the end. Therefore a committed AuditLog + pending-outbox
intermediate state cannot survive a process crash: crash before the outer
commit rolls back both writes. Revision 6 proves rollback-before-commit and
retry-after-restart, per review §4 item 5, instead of the Revision 5
manually-seeded state (retained only as seeded-state reconciliation).

## 3. Corrected PG-12 scenario (exact source + command)
Source: impl-snapshot/tests/test_pg12_crash_recovery.py +
impl-snapshot/tests/pg12_child.py. Every phase is a separate OS process
against an ephemeral PG16 database (tests/pg_guard.py, amos_test_<12hex>):

1. `pg12_child.py enqueue` — real app.audit_outbox.enqueue(), committed.
   Assert: outbox pending, audit_rows 0.
2. `pg12_child.py crash-deliver` — real deliver_pending(); Session.commit is
   patched in the child only, so after the AuditLog INSERT is flushed inside
   the delivery transaction (child asserts in-txn audit rows == 1 and prints
   it) the process SIGKILLs itself before the outer commit. Parent asserts
   returncode == -9 (SIGKILL, no cleanup handlers).
3. `pg12_child.py check` — committed state at crash boundary:
   outbox pending, audit_rows 0 (atomic rollback).
4. `pg12_child.py deliver` — restarted deliverer process:
   {'delivered': 1}; assert outbox delivered, audit_rows exactly 1.
5. `pg12_child.py deliver` again — second replay {'delivered': 0};
   assert still delivered, audit_rows exactly 1 (idempotent, no duplicates).

Command:
AMOS_PG_ADMIN_URL=postgresql+psycopg://postgres@/postgres?host=/tmp/pgtest&port=54329
AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1 .venv/bin/python -m pytest tests/test_pg12_crash_recovery.py -v -s
Result: 1 passed. Full output: evidence/pg12_crash_recovery_rev6.txt.
Environment: evidence/environment_rev6.txt (Python 3.12.3, pytest 9.2.0,
PostgreSQL 16.2).

## 4. Regression at same impl SHA
- PostgreSQL suite: evidence/pg_suite_rev6.txt — 2 passed (alembic upgrade
  head, pg_scenarios incl. seeded reconciliation + PG-17 503/owner unchanged,
  downgrade 005, upgrade 006). Overall PostgreSQL coverage remains PARTIAL.
- SQLite results from Revision 5 unchanged (no app/ change):
  evidence/sqlite_p0b_full.txt 7 passed; evidence/sqlite_full_suite.txt
  268 passed, 1 skipped.

## 5. CI: BLOCKED (unchanged)
No workflow run exists; token lacks workflow scope. No CI PASS claimed.
Local evidence above only.

## 6. Manifest
evidence/MANIFEST_REV6.sha256 lists SHA-256 of every file added/changed in
this revision, excluding the manifest itself.

Stop here for fixed-SHA independent review. P0-C NOT AUTHORIZED / not started.
