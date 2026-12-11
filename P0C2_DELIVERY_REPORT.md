# P0-C2 Implementation Delivery — Revision 4

- Implementation HEAD: `1155d6670fccf07a67f6f94c3171e04d0e37dcf9` (parent `d1cdf66` Revision 3)
- Review addressed: `REVIEWS/P0C2_IMPLEMENTATION_REVISION3_REVIEW_20261211.md` (commit `41a4c98`, verdict REVISE, sole blocker **C2-I1-R3**)
- Scheme: `P0C2_SCHEME.md` Revision 5 (`d0b4b3a`), scheme review PASS `87c9058`; non-production implementation authorized 2026-12-11. Scope not expanded: storage hard deadline (C2-I1-R2) accepted in Revision 3 review, C2-I2..I6 accepted in Revision 2 review, neither redone.
- CI: **BLOCKED** (no workflow run; not claimed PASS). PostgreSQL: **PARTIAL** (unchanged; no new PG run in this focused revision, Revision 2 PG evidence stands; the new lock test is SQLite evidence and is not represented as PostgreSQL proof). Real MinIO: Revision 2 scenario PASS stands; Revision 3/4 fault injection is a real-HTTP S3-shaped server, not claimed as real MinIO. Non-production; no deployment, no production migration 008, no secrets committed.

## C2-I1-R3 fix: timeout-path failure audit commit inside the processing deadline

Both timeout handlers previously enqueued the failure audit and committed with no DB wait bound after the deadline had expired; a contended DB lock could hold the request past the 10s processing budget.

| Change (`app/p0c_artifacts.py`) | Detail |
|---|---|
| `_bound_db_timeouts(db, proc_start)` | Now returns the bound and is documented must-call-before-enqueue: `enqueue()` flushes, and that flush is itself a DB write that can block on a competing lock. Bound derives from the same absolute deadline (`proc_start + process_budget()`); expired budget → 1ms minimal wait, fail closed, no fresh allowance. PG: `SET LOCAL lock_timeout`/`statement_timeout`; SQLite: `PRAGMA busy_timeout`. |
| `_failure_audit_bounded(...)` (new) | Shared by upload and download timeout branches: bound → enqueue → commit. Returns `True` iff the audit committed exactly once; on lock contention past the bound it rolls back and returns `False`. |
| Upload `except _ProcessBudgetExceeded` | Rollback and bounded object cleanup unchanged; failure audit now via `_failure_audit_bounded`; 503 detail reports it explicitly: `{"code": "process_budget_exceeded", "audit_written": <bool>}`. |
| Download `except _ProcessBudgetExceeded` | Spool unlink unchanged, session rolled back, failure audit via `_failure_audit_bounded`, same explicit `audit_written` in the 503 detail (previously this branch had no try/except at all — a blocked audit commit would have hung or 500'd). |
| Download success path | Bound moved before `enqueue()` (its flush could previously block unbounded before the bound was applied); commit unchanged. |
| `_reset_db_timeouts(db)` (new) | SQLite `busy_timeout` is per-connection and survives pool return; restored to the sqlite3 default (5000ms) after bounded audit work so a 1ms bound cannot poison the pooled connection for the next request. PG `SET LOCAL` expires with the transaction. |

## Fault-injection tests (`tests/test_p0c2_rev4.py`, real HTTP + DB lock)

Revision 3 `FaultS3` real-HTTP stall server + uvicorn subprocess, budget 1s, storage stall 6s. A competing SQLite writer (`BEGIN IMMEDIATE` + update) seizes the write lock after storage stall begins and holds it across the timeout handler:

- `test_upload_timeout_audit_bounded_under_db_lock`: upload-part stalls, write lock held → 503 `process_budget_exceeded` with `audit_written=false` in <2.5s; spool empty, 0 Artifact rows, no object/incomplete multipart, exactly 1 abort, 0 `process_budget_exceeded` audit rows (failure explicit, not silent). Same timeout without the lock → `audit_written=true`, audit exactly once. Same lease then uploads 201 (pool not poisoned).
- `test_download_timeout_audit_bounded_under_db_lock`: GET stalls, write lock held → 503 `audit_written=false` in <2.5s; spool empty, metadata row intact (1), 0 audit rows. Without lock → `audit_written=true`, exactly once. Normal download 200 with exact bytes after.

## Evidence (raw outputs in `evidence/`)

- `evidence/p0c2_rev4_matrix.txt`: `tests/test_p0c2_rev4.py` + `test_p0c2_rev3.py` + `test_p0c2_rev2.py` + `test_p0c2_artifacts.py` — **50 passed**.
- `evidence/p0c2_rev4_full_suite.txt`: full suite excl. pre-existing `test_postgres_integration` — **326 passed, 6 skipped** (PG-gated in that run).
- `evidence/p0c2_rev4_tests.txt`: summary. Manifest: `evidence/MANIFEST_P0C2_REV4.sha256`.
- Note: first full-suite run failed `test_http_memory_bound_50mb_and_concurrent` with `/tmp` tmpfs exhaustion (test leftovers, same class as Revision 3 note); after cleaning, that test passes standalone and the recorded full run is clean 326 passed.

## CI / PG / MinIO status (per item, no blanket PASS)

- CI: **BLOCKED** — no GitHub workflow run available; unchanged, not disguised.
- PostgreSQL: **PARTIAL** — unchanged from Revision 2 (PG16.2 scenarios incl. dual-process PG-29a/b); this focused revision did not re-run PG. The PG branch of `_bound_db_timeouts` (`SET LOCAL lock_timeout`/`statement_timeout` from remaining budget) is code-inspectable in the snapshot but has no new PG lock-contention run; not claimed as PG proof.
- Real MinIO: Revision 2 **PASS** for the scenario actually demonstrated stands, with its multipart-continuation server limitation. Revision 4 fault injection uses a real-HTTP S3-shaped fault server + SQLite lock and is **not** claimed as real-MinIO or PostgreSQL evidence.
- Production: untouched. No deployment, no production migration 008, `.github/` untracked and not committed, no `.env`/secrets in snapshot.

## Snapshot

`impl-snapshot/` refreshed in full from implementation HEAD `1155d66` via `git archive` (no `.github`, no `.env`, no secrets). Manifest: `evidence/MANIFEST_P0C2_REV4.sha256`.

Stop for independent fixed-SHA review. Production deployment/migration not authorized.
