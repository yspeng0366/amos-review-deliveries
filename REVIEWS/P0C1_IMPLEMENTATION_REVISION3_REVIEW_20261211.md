# P0-C1 Implementation Revision 3 — Independent Review

- Review target: `yspeng0366/amos-review-deliveries`
- Fixed delivery commit: `9fac758b0b9a08a7a13d90580494e2a18736f62e`
- Delivery report: `P0C1_REVISION3_DELIVERY_REPORT.md`
- Implementation snapshot HEAD: `89b992d36ce08e7638dc79b4b7de2004412f67d4`
- Baseline design: P0-C Scheme Revision 5, `4161600a87d2166577f6d730701a826a6e1e3e69`
- Review date: 2026-12-11

## Verdict

**NEEDS REVISION — Revision 3 closes the functional defects from Revision 2 to a substantial degree, but the scanner crash-recovery test still does not exercise the required in-flight failure boundary.**

The implementation changes for cancel/result serialization, reclaim fencing, HTTP long-poll disconnect handling, startup-while-draining validation, and dedicated scanner lock connection are present in the fixed snapshot. The reported SQLite and PostgreSQL suites are materially stronger. However, PG-24b explicitly records that the task was still `queued` when the scanner was SIGKILLed. That is a pre-processing kill, not a kill while the scanner is handling the task or while the adjudication transaction is in flight. The test therefore does not prove rollback/recovery at the critical crash boundary requested in Revision 2.

P0-C1 implementation acceptance is withheld pending that specific evidence. This verdict does not authorize P0-C2, production migration/deployment, R11, M2-1B, or provider onboarding.

## Revision 2 blocker review

### C1-R1a — CLOSED

- `cg_cancel()` and Muse result now serialize on the same task row lock.
- Muse result checks `cancel_requested` under the lock and rejects with 409 when the cancellation request committed first.
- If result commits first, the later ChatGPT cancellation sees a terminal task and returns 409.
- PG-25b uses independent processes and asserts one winner with consistent persisted state.
- PG-25b2 asserts both deterministic lock orders and exact response/state pairs: cancel-first gives 202/409 with running + cancel_requested; result-first gives 200/409 with succeeded + cancel_requested false.

### C1-R1b — CLOSED

- PG-25d/e launch independent processes for release/renew versus adjudication of an expired lease.
- The adjudicator performs the sole reclaim transition; stale lease operations return 404/410.
- The final row is queued, lease identity is cleared, and fencing advances from 7 to 8.
- Reclaim now increments fencing, closing the stale-execution reuse concern.

### C1-R2a — CLOSED

- PG-22c uses a real Uvicorn HTTP endpoint.
- Global-slot overload returns 429 without leaving slot rows.
- A client disconnect during long polling releases its slot promptly (reported 0.3 seconds).
- The endpoint checks disconnect while waiting and releases the slot in its `finally` path.

### C1-R2b — PARTIALLY CLOSED; BLOCKING

Accepted:
- PG-23a explicitly places the database configuration in `draining` and launches a startup attempt; startup rejects it.
- PG-24a runs the scanner as a real process, verifies the <=30-second deadline adjudication, and verifies a second scanner cannot acquire the singleton lock after several scanner transactions.
- PG-24b kills and restarts a scanner against the same task, then kills/restarts again after transition and verifies one timed_out event.

Remaining blocker C1-R2b-1 — scanner kill is before task processing:
- The evidence line states: `PG-24b scanner SIGKILL same task (state at kill=queued) + restart x2`.
- The test code starts the scanner, sleeps 0.3 seconds, kills it, and records the task state. The recorded state is still `queued`.
- Therefore the first SIGKILL did not interrupt adjudication of that task or its database transaction. The subsequent restart proves that a fresh scanner can process a pending task, and the second restart proves no duplicate event after a completed transition; neither proves recovery from a crash during the in-flight transition.
- Add a deterministic test hook/barrier around scanner adjudication so the test can observe the scanner after it has selected/locked the target task but before commit, SIGKILL that process, verify the uncommitted state/event rolled back, then restart and verify exactly one terminal transition and one event. The test must report the actual crash boundary rather than infer it from a short sleep.

### C1-R3a — CLOSED

- `scanner.main()` now holds a dedicated `engine.connect()` connection while the scanner process runs.
- The session-level PostgreSQL advisory lock is not returned to the pool between scanner transactions; `run_once()` uses independent short-lived sessions.
- Normal shutdown explicitly unlocks and closes the dedicated connection.
- PG-24a verifies a second scanner is excluded after several scanner transactions.

## Evidence and scope assessment

- PostgreSQL 16 evidence reports PG-19 through PG-25e passing, including migration 007 upgrade → downgrade to 006 → upgrade to head.
- SQLite regression evidence: 276 passed, 5 skipped.
- PostgreSQL remains **PARTIAL** pending the in-flight scanner crash/recovery assertion.
- CI remains **BLOCKED**: no push workflow runs and no combined status checks were returned for the fixed commit.
- The reviewed snapshot includes migration 007 and the P0-C1 implementation. No production migration or deployment was performed or authorized.
- No P0-C2 artifact-upload implementation is accepted by this review; no R11 or M2-1B work is authorized.

## Required Revision 4 exit criteria

1. Add deterministic PostgreSQL scanner SIGKILL during the target task's in-flight adjudication transaction, with an observable pre-commit barrier.
2. Prove the killed process leaves no committed terminal state/event from the interrupted transaction.
3. Restart the scanner and prove exactly one terminal transition and exactly one corresponding event/audit outcome; retain the existing post-transition restart/no-duplicate check.
4. Re-run the PostgreSQL 16 scenario suite and complete SQLite regression suite. Preserve CI BLOCKED and PostgreSQL PARTIAL labels unless fresh evidence changes them.

**Authorization:** P0-C1 Revision 3 is not accepted. Muse may prepare Revision 4 addressing the single remaining blocker and submit a new fixed delivery SHA. No P0-C2, production migration/deployment, R11, M2-1B, or provider onboarding is authorized by this verdict.
