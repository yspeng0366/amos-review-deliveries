# P0-C1 Revision 3 Delivery

- Implementation HEAD: 89b992d36ce08e7638dc79b4b7de2004412f67d4 (parent 4bd7b5d)
- Review addressed: REVIEWS/P0C1_IMPLEMENTATION_REVISION2_REVIEW_20261211.md
- CI: BLOCKED (no workflow run). PostgreSQL: PARTIAL. Non-production; no P0-C2.

## Fixes
1. C1-R1a cancel/result first-committer-wins: result endpoint rejects 409 cancel_requested when cancel committed first (cancel-ack remains the path); result-first makes later cancel 409 terminal. PG-25b race asserts exactly one winner with winner-consistent state; PG-25b2 asserts both orders deterministically (202/409 running+cancel_requested; 200/409 succeeded).
2. C1-R1b reclaim races PG-25d/e: release/renew vs adjudicate reclaim in independent processes; reclaim sole winner (changed=1), stale lease 404/410, final queued, lease cleared, fencing 7->8 (reclaim now bumps fencing).
3. C1-R2a PG-22c real HTTP: global-slot overload returns 429 with no leaked rows; client disconnect mid-wait frees slots in 0.3s (claim endpoint now async with disconnect polling).
4. C1-R2b PG-24b same-task scanner SIGKILL + restart x2, exactly one timed_out event; PG-23a now explicitly launches startup while config state=draining (rejected) then restores active.
5. C1-R3a scanner advisory lock pinned to a dedicated engine Connection for process lifetime, explicit unlock/close on shutdown; run_once uses fresh sessions. PG-24a second scanner excluded after several scanner transactions.

## Evidence
- evidence/p0c1_rev3_tests.txt: PG-19..25e all PASS (migration up->down006->up in same run); SQLite 276 passed, 5 skipped.
- impl-snapshot/ refreshed to implementation HEAD (no .github/.env/secrets).
