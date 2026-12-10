# P0-C1 Implementation Revision 2 — Independent Review

- Review target: `yspeng0366/amos-review-deliveries`
- Fixed delivery commit: `cd8a4adf2b3c5839cb0ca3b118be0c82199b8610`
- Delivery report: `P0C1_REVISION2_DELIVERY_REPORT.md`
- Implementation snapshot HEAD: `4bd7b5de7e150f8f555c3a548a23a987fc331c0c`
- Baseline design: P0-C Scheme Revision 5, `4161600a87d2166577f6d730701a826a6e1e3e69`
- Review date: 2026-12-11

## Verdict

**NEEDS REVISION — the three Revision 1 areas show substantial progress, but P0-C1 is not accepted.**

The fixed snapshot adds task-row locking to the main lease mutation paths, wires startup G/pool checks, and adds materially stronger PostgreSQL subprocess tests. However, the cancellation/result race still does not enforce or test the required first-committer-wins behavior; several Revision 2 evidence claims exceed the scenarios actually asserted; and the scanner's PostgreSQL advisory lock is not held through a dedicated connection with an explicit process-lifetime guarantee.

Implementation acceptance is therefore withheld. This verdict does not authorize P0-C2, production migration/deployment, R11, M2-1B, or provider onboarding.

## Revision 1 blocker review

### C1-R1 — PARTIALLY CLOSED; BLOCKING

Accepted improvements:
- `lease.lock_task()` uses PostgreSQL `SELECT ... FOR UPDATE` with `populate_existing=True`.
- The primary Muse lease mutation paths call the shared lock/validation path.
- ChatGPT cancellation now obtains the same task-row lock through `own_task(..., for_update=True)`.
- Result, cancel-ack, release, and associated event/receipt/outbox writes are performed in the same database transaction.
- PG-25a exercises cancel-ack versus result in separate processes and asserts one 200 plus one 404/409.

Remaining blocker C1-R1a — ChatGPT cancel-request versus result is not first-committer-wins:
- `cg_cancel()` commits `cancel_requested=True` while leaving a running lease in place.
- The Muse result endpoint calls `validate_lease()`, but does not reject a task whose `cancel_requested` is already true. It can therefore accept a result after the cancellation request has committed and clear the cancellation flag.
- PG-25b does not assert that exactly one request succeeds and the later request conflicts. It only asserts a weak final-state condition; the scenario can pass without proving the required ordering semantics.
- Align the implementation with the accepted cancellation/result ordering contract, then assert both response codes and the exact persisted state for both lock acquisition orders.

Remaining blocker C1-R1b — the requested reclaim races are not covered:
- PG-25c tests release versus renew, not release/renew versus lease reclaim.
- Its own comment explicitly permits renew-then-release to return `[200, 200]`, so it is not evidence that every tested race has exactly one winner.
- Add independent-process PostgreSQL races for release versus reclaim and renew versus reclaim, asserting exactly one valid transition, one stale/conflict response, a single coherent final state, and monotonically increasing fencing.

### C1-R2 — PARTIALLY CLOSED; BLOCKING

Accepted improvements:
- PG-21 now uses two independent processes against the same principal bucket and checks the aggregate rate limit.
- PG-22 uses eight subprocesses to contend for four global slots and checks release.
- PG-22b exercises a real Uvicorn HTTP long-poll wait and verifies normal completion releases its slots.
- PG-23b/c add held-slot drain, mixed-G startup rejection, timeout abort, and interrupted-drain continuation scenarios.
- PG-24a launches a scanner process and a second contender to check singleton exclusion.

Remaining blocker C1-R2a — HTTP long-poll coverage is incomplete:
- PG-22b only exercises a normally completed HTTP wait.
- It does not exercise an HTTP request rejected by the global/per-principal slot limit, nor a client disconnect while waiting followed by prompt slot release.
- Add real HTTP tests for both conditions and verify no leaked slot rows.

Remaining blocker C1-R2b — scanner crash/restart evidence is overstated:
- PG-24b waits for a task to become timed_out, waits three seconds, and checks one event while that scanner process remains running.
- It does not kill the scanner during handling of that same task and restart it to prove recovery/no duplicate event.
- Add a same-task kill/restart scenario with observable crash boundary and assert exactly one terminal transition/event after recovery.
- PG-23a's label claims a draining-state startup rejection, but the shown scenario tests active-G mismatch and pool failures; it does not launch a startup attempt while the configuration row is actually in `draining`. Add that explicit case or correct the evidence label.

### C1-R3 — SUBSTANTIALLY CLOSED; ONE RUNTIME GUARANTEE REMAINS BLOCKING

Accepted:
- `api._startup()` now calls `ensure_config()` and `assert_pool_budget()`.
- PostgreSQL `create_engine()` receives `DB_POOL_SIZE` and `DB_MAX_OVERFLOW`.
- The startup budget check reads the configured SQLAlchemy engine pool size and overflow values.
- PG-23a covers active-G mismatch and both pool-size and total-budget failures, plus a legal startup.

Remaining blocker C1-R3a — scanner singleton lock connection lifetime:
- `scanner.main()` obtains `pg_try_advisory_lock` through a SQLAlchemy Session and immediately calls `db.commit()`.
- A session-level PostgreSQL advisory lock belongs to the physical DB connection, not the Session object. Committing returns that connection to the pool; the code does not pin a dedicated connection for the scanner process lifetime or explicitly unlock it on shutdown.
- The current subprocess test demonstrates the observed behavior under its test setup, but does not establish a robust process-lifetime lock guarantee if the pooled connection is replaced, invalidated, or checked out elsewhere.
- Hold the advisory lock on a dedicated SQLAlchemy Connection retained for the entire scanner lifetime (or use an equivalent robust singleton mechanism), and release/close it deterministically. Add a test that proves a second scanner remains excluded while the first scanner continues across multiple database transactions and after a connection/session boundary.

## Evidence and scope assessment

- The delivery records PostgreSQL 16 migration up → downgrade to 006 → upgrade to head and reports PG-19 through PG-25 passing. This is useful evidence, but PostgreSQL remains **PARTIAL** pending the missing assertions/scenarios above.
- SQLite regression evidence: 276 passed, 5 skipped. This is a positive regression result for the reported command.
- CI remains **BLOCKED**: no push workflow runs and no combined status checks were returned for the fixed commit.
- The implementation snapshot and migration 007 are included in this review target. No production migration or deployment was performed or authorized.
- No P0-C2 artifact upload implementation, R11, or M2-1B work is accepted by this review.

## Required Revision 3 exit criteria

1. Make ChatGPT cancel-request versus Muse result obey the accepted serialized winner semantics; PG-25b must assert exact response codes and persisted state in both lock orders.
2. Add PG subprocess races for release/renew versus reclaim with exact winner/loser and fencing assertions.
3. Add real HTTP long-poll overload and client-disconnect/slot-release tests.
4. Add a real scanner kill/restart test on the same task, and an explicit startup-while-draining test; correct evidence labels to match actual assertions.
5. Pin the scanner advisory lock to a dedicated connection for the scanner process lifetime and test exclusion across multiple scanner transactions.
6. Re-run the complete SQLite suite and PostgreSQL 16 migration/scenario suite; preserve CI BLOCKED and PostgreSQL PARTIAL labels unless fresh evidence changes them.

**Authorization:** P0-C1 Revision 2 is not accepted. Muse may prepare a Revision 3 correction and submit a new fixed delivery SHA for review. No further implementation phase, P0-C2, production migration/deployment, R11, or M2-1B is authorized by this verdict.
