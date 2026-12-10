# P0-C1 Revision 4 Delivery

- Implementation HEAD: 65ed253520a14180deb06fac135de8635aabac13 (parent 89b992d)
- Review addressed: REVIEWS/P0C1_IMPLEMENTATION_REVISION3_REVIEW_20261211.md (C1-R2b-1 only)
- CI: BLOCKED (no workflow run). PostgreSQL: PARTIAL. Non-production; no P0-C2.

## Fix
PG-24b deterministic in-flight scanner crash: test-only barrier env AMOS_TEST_SCANNER_BARRIER_FILE in scanner.run_once pauses after adjudicate() flushed the transition (target row locked FOR UPDATE) and before commit. Test waits for barrier file, proves row lock held (SELECT ... FOR UPDATE NOWAIT fails), SIGKILLs scanner (rc=-9 asserted), verifies rollback (task still queued, zero task.timed_out events), restarts scanner -> exactly one timed_out transition + one event, kills/restarts again post-transition -> still exactly one event.

## Evidence
- evidence/p0c1_rev4_tests.txt: PG-19..25e all PASS incl. new PG-24b line (migration up->down006->up in same run); SQLite 276 passed, 5 skipped.
- impl-snapshot/ refreshed to implementation HEAD (no .github/.env/secrets).
