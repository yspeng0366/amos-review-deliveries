# P0-C2 Implementation Delivery — Revision 5

- Implementation HEAD: `6d05db2ba7fdec238b0fd5a2bee3c05b250bd1c2` (parent `1155d66` Revision 4)
- Review addressed: `REVIEWS/P0C2_IMPLEMENTATION_REVISION4_REVIEW_20261211.md` (commit `9ea8454`, verdict REVISE, sole blocker **C2-I1-R4**)
- Scheme: `P0C2_SCHEME.md` Revision 5 (`d0b4b3a`), scheme review PASS `87c9058`; non-production implementation authorized 2026-12-11. Scope not expanded: C2-I1-R3 timeout-audit bound accepted in Revision 4 review, C2-I1-R2 storage deadline and C2-I2..I6 accepted earlier, none redone.
- CI: **BLOCKED** (no workflow run; not claimed PASS). PostgreSQL: **PARTIAL** (unchanged; no new PG run in this focused revision, Revision 2 PG evidence stands; the new tests are SQLite evidence and are not represented as PostgreSQL proof). Real MinIO: Revision 2 scenario PASS stands; Revision 5 tests use in-process TestClient + a local uvicorn subprocess with local storage, not claimed as real MinIO. Non-production; no deployment, no production migration 008, no secrets committed.

## C2-I1-R4 fix: pooled SQLite `busy_timeout` restored on every path

`_bound_db_timeouts()` sets a per-connection `PRAGMA busy_timeout` from the remaining processing budget; SQLite connection state survives pool return. Revision 4 restored it only in `_failure_audit_bounded` and after the download success commit, so a successful upload / idempotent replay / failed download audit could return a pooled connection carrying a near-deadline timeout (down to 1ms), making unrelated later writes fail prematurely with SQLITE_BUSY.

| Change (`app/p0c_artifacts.py`) | Detail |
|---|---|
| `upload_artifact()` outer `finally` | Now calls `_reset_db_timeouts(db)` on every exit after any `_bound_db_timeouts()` call: success, idempotent replay, deny (cancel-requested / idempotency conflict / lease validation), storage failure, audit failure, timeout. Previously the `finally` only unlinked the spool. |
| `download_artifact()` success audit | Bound → enqueue → commit now wrapped in `try/except/finally`: `finally` always restores; on enqueue/commit exception the session is rolled back, the spool unlinked, and `503 {"code": "audit_unavailable"}` raised (previously an unhandled 500 with leaked spool and poisoned connection). |
| `_reset_db_timeouts(db)` hardened | If the restore PRAGMA fails because the session is in pending-rollback state (e.g. a deny/audit commit hit the bound under lock), it rolls back and retries once instead of silently leaving the poisoned timeout. Call sites are request-end / post-commit only. PostgreSQL `SET LOCAL` semantics unchanged (expires with the transaction, nothing to reset). |

## Regression tests (`tests/test_p0c2_rev5.py`)

- `test_busy_timeout_restored_all_paths` (in-process, StaticPool single pooled connection, 1s budget so the in-request bound is <1000ms and a missing restore is unambiguous): observes `PRAGMA busy_timeout` == 5000 before and after successful upload (201), idempotent replay (200), successful download (200, exact bytes), and an injected exception during the bounded download audit enqueue (503 `audit_unavailable`, spool empty); pool remains usable for a subsequent download + upload.
- `test_pooled_connection_waits_under_competing_lock_after_upload` (uvicorn subprocess, file DB, real HTTP, 1s budget): after a successful upload, a competing writer holds the SQLite write lock for 1.5s (> the <1s request bound, < 5000ms default) while an unrelated task-create write runs; it waits and succeeds (elapsed ≥1.4s) instead of failing fast with SQLITE_BUSY — behavioral proof the pooled connection was restored.
- Both tests were verified to **fail on the Revision 4 code** (fix stashed) and pass with the fix. Existing Revision 4 timeout-path lock tests (`audit_written` true/false behavior) are retained unchanged in the matrix.

## Evidence (raw outputs in `evidence/`)

- `evidence/p0c2_rev5_matrix.txt`: `tests/test_p0c2_rev5.py` + `test_p0c2_rev4.py` + `test_p0c2_rev3.py` + `test_p0c2_rev2.py` + `test_p0c2_artifacts.py` — **52 passed**.
- `evidence/p0c2_rev5_full_suite.txt`: full suite excl. pre-existing `test_postgres_integration` — **328 passed, 6 skipped** (PG-gated in that run).
- `evidence/p0c2_rev5_tests.txt`: summary. Manifest: `evidence/MANIFEST_P0C2_REV5.sha256`.
- Note: first matrix run failed `test_http_memory_bound_50mb_and_concurrent` with `/tmp` tmpfs exhaustion (test leftovers, same class as Revision 3/4 notes); that test passes standalone after cleaning and the recorded matrix run is clean 52 passed.

## CI / PG / MinIO status (per item, no blanket PASS)

- CI: **BLOCKED** — no GitHub workflow run available; unchanged, not disguised.
- PostgreSQL: **PARTIAL** — unchanged from Revision 2 (PG16.2 scenarios incl. dual-process PG-29a/b); this focused revision did not re-run PG. The PG branch (`SET LOCAL lock_timeout`/`statement_timeout`, transaction-scoped) is code-inspectable in the snapshot; the SQLite `busy_timeout` restore is not PG evidence and is not claimed as such.
- Real MinIO: Revision 2 **PASS** for the scenario actually demonstrated stands, with its multipart-continuation server limitation. Revision 5 tests are SQLite/TestClient + local-storage subprocess evidence, **not** claimed as real-MinIO evidence.
- Production: untouched. No deployment, no production migration 008, `.github/` untracked and not committed, no `.env`/secrets in snapshot.

## Snapshot

`impl-snapshot/` refreshed in full from implementation HEAD `6d05db2` via `git archive` (no `.github`, no `.env`, no secrets). Manifest: `evidence/MANIFEST_P0C2_REV5.sha256`.

Stop for independent fixed-SHA review. Production deployment/migration not authorized.
