# P0-C2 Implementation Delivery — Revision 6

- Implementation HEAD: `694d8e01b710fb01e0160da58a5b3edf629ffc9d` (parent `6d05db2` Revision 5)
- Review addressed: `REVIEWS/P0C2_IMPLEMENTATION_REVISION5_REVIEW_20261211.md` (commit `2813b44`, verdict REVISE, sole blocker **C2-I1-R5**)
- Scheme: `P0C2_SCHEME.md` Revision 5 (`d0b4b3a`), scheme review PASS `87c9058`; non-production implementation authorized 2026-12-11. Scope not expanded: C2-I1-R4 pooled-timeout restoration accepted in Revision 5 review, earlier items accepted before, none redone.
- CI: **BLOCKED** (no workflow run; not claimed PASS). PostgreSQL: **PARTIAL** (unchanged; no new PG run in this focused revision, Revision 2 PG evidence stands; the new tests are SQLite evidence and are not represented as PostgreSQL proof). Real MinIO: Revision 2 scenario PASS stands; Revision 6 tests are SQLite fault-injection evidence, not claimed as real MinIO. Non-production; no deployment, no production migration 008, no secrets committed.

## C2-I1-R5 fix: double reset failure discards the connection

Revision 5's `_reset_db_timeouts(db)` swallowed a second `PRAGMA busy_timeout = 5000` failure with `pass`, so a connection whose reset failed twice could return to the pool still carrying the request's low `busy_timeout` (potentially 1ms) — recreating the cross-request SQLITE_BUSY failure mode.

| Change (`app/p0c_artifacts.py`) | Detail |
|---|---|
| Capture pool record up front | Before the first reset attempt, capture `db.connection().connection._connection_record`. Rollback between attempts may already have returned the poisoned connection to the pool, where Session/Connection `invalidate()` is a no-op; the captured record can still be invalidated. |
| Double-failure path | Instead of `pass`: `detach()` + `invalidate()` the current checkout, `invalidate()` the captured pool record, then best-effort `db.rollback()`. The DBAPI connection is discarded and cannot re-enter the pool with stale PRAGMA state; the next request gets a fresh connection. |
| Normal paths unchanged | Successful first/retry reset behavior, PostgreSQL `SET LOCAL` no-op, and all Revision 5 call sites are untouched. |

## Regression tests (`tests/test_p0c2_rev6.py`)

- `test_double_reset_failure_discards_connection` (file-backed SQLite, own engine): sets `busy_timeout = 1`, monkeypatches `p0c_artifacts.text` to raise so both reset attempts fail, then proves the next session gets a **different DBAPI connection** with `busy_timeout == 5000`, existing data intact, and writes usable.
- `test_double_reset_failure_pending_rollback_discards`: same, but the session enters reset in pending-rollback state (real DB error first) — the state the retry path exists for.
- Both tests were verified to **fail on the Revision 5 code** (fix stashed: 2 failed) and pass with the fix (2 passed). Existing Revision 5 successful-reset tests and C2-I1-R3 bounded failure-audit tests remain in the matrix, passing.

## Evidence (raw outputs in `evidence/`)

- `evidence/p0c2_rev6_matrix.txt`: `tests/test_p0c2_rev6.py` + `test_p0c2_rev5.py` + `test_p0c2_rev4.py` + `test_p0c2_rev3.py` + `test_p0c2_rev2.py` + `test_p0c2_artifacts.py` — **54 passed**.
- `evidence/p0c2_rev6_full_suite.txt`: full suite excl. pre-existing `test_postgres_integration` — final recorded run **328 passed, 2 failed, 6 skipped**; both failures are pre-existing timing-sensitive storage-deadline tests (`test_multipart_parts_share_one_deadline`, `test_storage_read_stall_and_trickle_hard_deadline`) that pass standalone and in the matrix. Earlier full-suite attempts this revision: 329 passed with 1 rotating failure each (`test_http_memory_bound_50mb_and_concurrent` under `/tmp` tmpfs exhaustion — same class as Revision 3/4/5 notes, passes standalone after cleaning; `test_download_timeout_audit_bounded_under_db_lock` timing, passes standalone). No failure is in code touched by this revision; not claimed as a clean full-suite PASS.
- `evidence/p0c2_rev6_tests.txt`: summary. Manifest: `evidence/MANIFEST_P0C2_REV6.sha256`.

## CI / PG / MinIO status (per item, no blanket PASS)

- CI: **BLOCKED** — no GitHub workflow run available; unchanged, not disguised.
- PostgreSQL: **PARTIAL** — unchanged from Revision 2 (PG16.2 scenarios incl. dual-process PG-29a/b); this focused revision did not re-run PG. The PG branch (`SET LOCAL lock_timeout`/`statement_timeout`, transaction-scoped) is code-inspectable in the snapshot; the SQLite reset-discard is not PG evidence and is not claimed as such.
- Real MinIO: Revision 2 **PASS** for the scenario actually demonstrated stands, with its multipart-continuation server limitation. Revision 6 tests are SQLite fault-injection evidence, **not** claimed as real-MinIO evidence.
- Production: untouched. No deployment, no production migration 008, `.github/` untracked and not committed, no `.env`/secrets in snapshot.

## Snapshot

`impl-snapshot/` refreshed in full from implementation HEAD `694d8e0` via `git archive` (no `.github`, no `.env`, no secrets). Manifest: `evidence/MANIFEST_P0C2_REV6.sha256`.

Stop for independent fixed-SHA review. Production deployment/migration not authorized.
