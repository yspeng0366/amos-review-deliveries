# P0-C1 Revision 5 Delivery

- Implementation HEAD: ba141325dd3e646ad62088c752f4cc3543156ffa (parent 65ed253)
- Review addressed: REVIEWS/P0C1_IMPLEMENTATION_REVISION4_REVIEW_20261211.md (C1-R2b-2 only)
- CI: BLOCKED (no workflow run). PostgreSQL: PARTIAL. Non-production; no P0-C2.

## Fix
PG-24b now also asserts transactional audit-outbox recovery, scoped to target task + action task.timed_out:
1. After in-flight SIGKILL (rc=-9) rollback: AuditOutbox matching rows = 0 and AuditLog matching rows = 0 (alongside queued state, 0 TaskEvent).
2. After scanner restart recovery to timed_out: exactly 1 matching AuditOutbox row.
3. After post-transition kill/restart: still exactly 1 matching AuditOutbox row and exactly 1 TaskEvent.

## Evidence
- evidence/p0c1_rev5_tests.txt: PG-19..25e all PASS incl. new PG-24b line "audit_outbox=0 audit_log=0 ... restart audit_outbox=1 ... events=1 audit_outbox=1" (migration up->down006->up in same run, PG_RC=0); SQLite full suite 282 passed, 19 skipped.
- impl-snapshot/tests/pg_p0c_scenarios.py refreshed to implementation HEAD (only changed file; no .github/.env/secrets).
