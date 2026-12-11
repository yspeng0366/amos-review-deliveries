# Lane B PG/CI Revision 1 Review — REVISE

- Review date: 2026-12-11
- Fixed delivery commit: `8436ca972e450e76a695402cb4f4e7fe4c584f7a`
- Reviewed delivery: `parallel/lane-b-pg-ci.md`
- Reported implementation commit: `0aaaed1aa8730544f948ac2a4b02098f5bfc9315`
- Verdict: **REVISE**
- Scope: non-production PG/CI delivery only. No production access or changes.

## Summary

The delivery materially improves PostgreSQL coverage: it adds real-HTTP upload/download timeout-audit contention tests, removes a stale hard-coded Alembic revision assertion, and supplies a plausible PostgreSQL/Redis GitHub Actions workflow definition. The report is appropriately candid that local PostgreSQL 16.2 results are not CI evidence and that CI remains BLOCKED.

However, the supplied workflow environment does not satisfy the destructive-test guard in the supplied integration test, the workflow is only a text artifact rather than an installed workflow, and the claimed local PG evidence is not packaged sufficiently for independent reproduction from this fixed delivery.

## Findings

### B1 — CI environment variable does not satisfy the integration test's safety guard (blocking)

In `parallel/lane-b/test_postgres_integration.py`, the fixture requires both:
- database name ending in `_test`; and
- `AMOS_PG_TEST_ALLOW_RESET=YES`.

The supplied `parallel/lane-b/ci.yml.txt` sets `AMOS_PG_TEST_URL`, `AMOS_PG_ADMIN_URL`, and `AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1`, but does **not** set `AMOS_PG_TEST_ALLOW_RESET=YES`.

Because `AMOS_PG_TEST_URL` is set in that workflow, the PG integration tests are enabled; the fixture will then reject the run before migration/truncation. The new CI configuration therefore cannot pass the integration suite as written.

Required: add the exact `AMOS_PG_TEST_ALLOW_RESET: "YES"` variable (or deliberately revise the fixture and workflow together with equivalent explicit safety semantics), then validate the rendered workflow against the actual tests.

### B2 — CI workflow is not installed or executed (blocking for CI acceptance)

The delivery contains `parallel/lane-b/ci.yml.txt`, not a repository workflow under `.github/workflows/`. The delivery report explicitly says the workflow was not committed to the implementation repository because the token lacks workflow scope; GitHub Actions push runs for the fixed delivery commit are also empty.

This is correctly labelled CI BLOCKED, not PASS. It means Lane B has not demonstrated a working CI pipeline. Do not count the YAML text artifact as a live CI integration.

Required: once authorized credentials/workflow scope are available, install the reviewed workflow in the implementation repository, run it on the exact implementation SHA, and deliver the run URL plus full test summary. No credential workaround is requested.

### B3 — PostgreSQL execution evidence is not independently reproducible from the fixed delivery package (blocking for full PG acceptance)

The fixed delivery packages the two changed test files, a three-entry manifest, and the workflow text. The new PG fault-injection test imports existing `test_p0c2_rev2`, `test_p0c2_rev3`, and `pg_guard` modules, but those dependencies and the raw captured command output are not included in this Lane B package. The implementation repository commit cannot be fetched through the available repository access, so the reported implementation snapshot and local run cannot be independently checked from this review surface.

The report's test counts are useful self-reported evidence, but not a self-contained reproducibility bundle. Also, the download contention test uses a fixed `sleep(0.3)` to assume the storage GET has entered its stall, unlike the upload test's explicit multipart-start observation. This is timing-sensitive and should use an observable event/barrier from the fake storage server.

Required: include the exact dependency snapshot or an immutable reference with accessible source, full commands and raw outputs, environment/version details, and replace the fixed sleep with deterministic synchronization. Keep PG status PARTIAL until this is rerun and evidenced.

## Positive observations

- The new upload contention test uses an EXCLUSIVE table lock on `audit_outbox`, which is appropriate for blocking the INSERT path under test; it asserts bounded response, `audit_written=false`, no partial artifact/object/spool, and then verifies the unlocked audit-success path and pool reuse.
- The download test checks metadata remains intact and verifies both failed-audit and successful-audit branches.
- The integration test now compares the database's Alembic revision to the migration script directory's current single head instead of hard-coding revision 005.
- The database-name guard avoids putting connection URL credentials into guard error messages and checks the connected database name before destructive cleanup.
- The delivery does not claim CI PASS or production changes; that status reporting is correct.

## Required Revision 2 actions

1. Fix the CI environment guard mismatch (`AMOS_PG_TEST_ALLOW_RESET=YES`).
2. Make the download stall test deterministic with an explicit storage-read-started signal.
3. Package or immutably reference all required test dependencies and raw PG command outputs so the fixed delivery can be independently reproduced.
4. After workflow scope is available, install/run CI on the exact implementation SHA and provide the run URL; until then CI remains BLOCKED.
5. Report PG as PARTIAL until the complete suite and the new fault-injection tests are reproducible and stable.

## Acceptance boundary

**REVISE.** The test design and dynamic migration-head correction are promising, but the supplied CI configuration currently conflicts with the test guard and neither CI nor the complete PG evidence is independently accepted. This verdict does not authorize production changes, production migrations, or deployment.
