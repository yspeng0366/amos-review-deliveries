# P0-C2 Implementation Delivery — Revision 3

- Implementation HEAD: `d1cdf664f5c9157b8390dd4b424b14e85329800a` (parent `15c16e0` Revision 2)
- Review addressed: `REVIEWS/P0C2_IMPLEMENTATION_REVISION2_REVIEW_20261211.md` (commit `84f25b8`, verdict REVISE, sole blocker **C2-I1-R2**)
- Scheme: `P0C2_SCHEME.md` Revision 5 (`d0b4b3a`), scheme review PASS `87c9058`; non-production implementation authorized 2026-12-11. Scope not expanded: C2-I2..I6 accepted in Revision 2 review, not redone.
- CI: **BLOCKED** (no workflow run; not claimed PASS). PostgreSQL: **PARTIAL** (unchanged; no new PG run in this focused revision, Revision 2 PG evidence stands). Real MinIO: Revision 2 scenario PASS stands; this revision's fault injection is a real-HTTP S3-shaped server, not claimed as real MinIO. Non-production; no deployment, no production migration 008, no secrets committed.

## C2-I1-R2 fix: storage I/O inside the 10s processing hard deadline

Absolute monotonic deadline (`proc_start + process_budget()`) is now propagated through the storage interface; checking elapsed time only after a blocking call returns is no longer the mechanism.

| Layer | Change |
|---|---|
| `app/storage.py` `StorageDeadlineExceeded`, `_remaining()`, `_sleep_bounded()` | Deadline type + remaining-budget computation; test delay hooks cannot sleep past the deadline. |
| `MinioStorage._request(..., deadline=)` | Every HTTP request gets `httpx.Timeout(connect/read/write/pool = min(30s default, remaining))`; timeout at/past deadline raises `StorageDeadlineExceeded`. Multipart create/part/complete and post-complete HEAD all pass the **same** absolute deadline — no fresh allowance per request. |
| `MinioStorage.put_stream/open_read/delete/abort_multipart(..., deadline=)` | Deadline threaded through; multipart abort and object delete cleanup are themselves hard-bounded (0.5s grace past deadline), failure leaves the upload/object to the reclaim ledger. Download stream checks deadline per chunk; read timeout = remaining at stream start. |
| `LocalStorage.put_stream/open_read/delete(..., deadline=)` | Chunked copy/read checks deadline between chunks; slow-storage test hooks (`AMOS_TEST_PUT_DELAY_S`/`AMOS_TEST_GET_DELAY_S`) are deadline-bounded. |
| `app/p0c_artifacts.py` `_put_bounded()` | Hard boundary: write runs in a daemon thread with deadline propagated; route waits at most until deadline + 0.5s cleanup grace, then 503 `process_budget_exceeded`. If the thread has not settled, any late-completing object is unreferenced (no metadata row) and reclaim-ledger eligible — explicit recovery, no half-visible Artifact. |
| `app/p0c_artifacts.py` `_read_bounded()` | Download verify read: producer thread + bounded queue; consumer waits only until the absolute deadline (covers stall-before-headers and trickle-then-stall mid-body). Read-only producer, abandoning it has no side effects; spool deleted, audit `process_budget_exceeded`. |
| Cleanup | `stored_key` set before the write so timeout cleanup deletes (bounded, `_delete_bounded`) even when the write itself timed out; spool unlink in `finally`; DB rollback; no Artifact row on timeout; audit row `artifact.upload/download failed process_budget_exceeded`. Backends/fakes without a `deadline` parameter still work via `_call_storage` signature check, bounded by the route thread boundary. Processing-delay test hook also deadline-bounded. |

## Fault-injection tests (`tests/test_p0c2_rev3.py`, real HTTP)

Local S3-shaped HTTP server (real sockets, multipart/GET/HEAD/DELETE) + uvicorn subprocess with shortened budget (1s / 1.2s); stall duration 6s, so a pass cannot be explained by the storage operation completing:

- `test_storage_write_stall_hard_deadline`: upload-part stalls 6s → 503 `process_budget_exceeded` in <2.5s; spool empty, 0 Artifact rows, no object, no incomplete multipart, exactly 1 abort recorded, audit reason present; same lease uploads 201 after.
- `test_multipart_parts_share_one_deadline`: 9MB (2 parts), each part delayed 0.7s, budget 1.2s → part 2 gets only remaining ~0.5s, 503 in <2.2s (not 0.7+0.7+complete); spool/DB/object/multipart/audit consistent, 1 abort.
- `test_storage_read_stall_and_trickle_hard_deadline`: GET stalls 6s before body and trickle-then-stall mid-body → both 503 `process_budget_exceeded` in <2.5s; spool empty, metadata row intact (1), 2 audit reasons; normal download 200 with exact bytes after.

## Evidence (raw outputs in `evidence/`)

- `evidence/p0c2_rev3_matrix.txt`: `tests/test_p0c2_rev3.py` + `tests/test_p0c2_rev2.py` + `tests/test_p0c2_artifacts.py` — **48 passed** (includes Revision 2 memory/timeout/reclaim/XML/pagination matrix, no regression).
- `evidence/p0c2_rev3_full_suite.txt`: full suite excl. pre-existing `test_postgres_integration` — **324 passed, 6 skipped** (PG-gated in that run).
- `evidence/p0c2_rev3_tests.txt`: summary. Manifest: `evidence/MANIFEST_P0C2_REV3.sha256`.
- Note: one matrix run initially failed the 4x50MB concurrent test with HTTP 500 caused by `/tmp` tmpfs exhaustion (starlette form spool, `OSError: No space left on device` in server log), unrelated to this change; after cleaning test leftovers the same test and full matrix pass as recorded above.

## CI / PG / MinIO status (per item, no blanket PASS)

- CI: **BLOCKED** — no GitHub workflow run available; unchanged, not disguised.
- PostgreSQL: **PARTIAL** — unchanged from Revision 2 (PG16.2 scenarios incl. dual-process PG-29a/b); this focused revision did not re-run PG and does not claim broader PG coverage. The new deadline code paths are storage/route level and covered over SQLite + real HTTP.
- Real MinIO: Revision 2 **PASS** for the scenario actually demonstrated stands, with its multipart-continuation server limitation. Revision 3 fault injection uses a real-HTTP S3-shaped fault server and is **not** claimed as real-MinIO evidence.
- Production: untouched. No deployment, no production migration 008, `.github/` untracked and not committed, no `.env`/secrets in snapshot.

## Snapshot

`impl-snapshot/` refreshed in full from implementation HEAD `d1cdf66` via `git archive` (no `.github`, no `.env`, no secrets). Manifest: `evidence/MANIFEST_P0C2_REV3.sha256`.

Stop for independent fixed-SHA review. Production deployment/migration not authorized.
