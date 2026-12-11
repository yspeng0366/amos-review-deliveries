# P0-C2 Implementation Delivery — Revision 2

- Implementation HEAD: `15c16e0e66b3bb4d2c7af428599a5a0890576524` (parent `a54f701` Revision 1)
- Review addressed: `REVIEWS/P0C2_IMPLEMENTATION_REVISION1_REVIEW_20261211.md` (verdict REVISE, blockers C2-I1..C2-I6)
- Scheme: `P0C2_SCHEME.md` Revision 5 (`d0b4b3a`), review PASS `87c9058`; non-production implementation authorized 2026-12-11.
- CI: **BLOCKED** (no workflow run; not claimed PASS). PostgreSQL: **PARTIAL**. Real MinIO: **PASS** (real server scenario, below). Non-production; no deployment, no production migration, no secrets committed.

## C2-I1..C2-I6 revision mapping

| Item | Fix (file / function) | Tests |
|---|---|---|
| C2-I1 total/send deadlines, processing budget incl. commit, cleanup | `app/p0c_artifacts.py`: `UploadAuthMiddleware.__call__` (upload receive 120s + idle 15s + total 150s via bounded `wrapped_receive` and total `asyncio.wait_for`), `UploadAuthMiddleware._download` (send 120s + total 150s bounded ASGI send), `_SpoolStreamingResponse` (send/total deadline, disconnect watcher, spool unlink in `finally`), `upload_artifact` (`_check_budget` around magic/lease/storage/audit/commit; `_bound_db_timeouts` PG lock/statement timeout + SQLite busy_timeout bounded by remaining budget; over-budget stored bytes deleted, rollback, 503; commit landing over budget returns 503 with complete row, same-key retry 200), `download_artifact` (verify spool + audit commit inside 10s budget). Deadlines env-shortenable for tests (`ARTIFACT_*_S`), production defaults frozen 120/15/10/120/150. | `tests/test_p0c2_rev2.py::test_http_idle_and_slow_drip_and_disconnect_cleanup`, `test_http_total_deadline_cleanup`, `test_http_processing_timeout_cleanup`, `test_http_download_send_timeout_and_disconnect_cleanup`, `test_process_budget_covers_audit_and_commit` (real uvicorn subprocess + raw sockets; spool/DB/storage final state asserted) |
| C2-I2 streaming JSON, bounded memory | `app/p0c_artifacts.py`: `_JsonStreamValidator` incremental byte-level grammar validator (no whole-file read, no materialized string/number/document, depth cap 512, incremental UTF-8), `validate_json_stream` 64KB chunks, `_validate_text_stream` incremental UTF-8; `check_content` JSON/text branches stream. | `test_streaming_json_validator_matches_stdlib`, `test_check_content_streaming_boundaries`, `test_legacy_put_get_zero_calls_all_mime`, `test_http_memory_bound_50mb_and_concurrent`: server VmHWM delta 50MB JSON 3.4MB / text 0.6MB / PNG 0.7MB (assert <16MB each), 4x50MB concurrent JSON delta 11.2MB (assert <64MB), legacy `put(bytes)`/`get()` zero calls |
| C2-I3 reclaim pre-external claim gate + heartbeat loss | `app/reclaim.py`: `verify_claim_for_external` single conditional UPDATE on DB clock (`clock_timestamp()` PG / `CURRENT_TIMESTAMP` SQLite) verifying `claimed_by` + `claim_generation` + undecided status + unexpired lease, renewing in the same update when remaining <=25s (hard timeout 20s + 5s margin), zero rows => external op not started; `claim_remaining_seconds`; `run_reclaim` heartbeat thread sets `lost_claim` event propagated to main thread (blocks new external op, discards mid-execution result). | `test_reclaim_gate_expired_claim_never_starts_external`, `test_reclaim_gate_b_takeover_before_a_resumes`, `test_reclaim_gate_short_remaining_renews_then_executes`, `test_reclaim_heartbeat_loss_propagates_to_main`, `test_verify_claim_for_external_unit` (deterministic `before_external_hook`; zero external calls asserted, takeover completes, exactly one result audit) |
| C2-I4 PG-29 true dual-process | `tests/pg_p0c2_scenarios.py` PG-29a/PG-29b: two independent OS processes with barrier files against real PG16; A claims, lease expires, A resumes (heartbeat + 3 result settles rowcount=0, no audit), B generation+1 takeover completes, exactly one audit; PG-29b B takeover first, A late results discarded. Wording corrected: multi-process scenario, not single-process sequential SQL. | PG-29a/PG-29b PASS in `evidence/p0c2_rev2_pg.txt` |
| C2-I5 MinIO XML entity/Unicode decoding | `app/storage.py`: `_xml_root`/`_child_text`/`_children` standard `xml.etree.ElementTree` parsing (namespace-agnostic) for `MinioStorage.list_keys`/`list_incomplete_multipart` and multipart create/complete; ETag XML-escaped on complete. | `test_minio_entity_unicode_referenced_not_candidate` (&/</>/Unicode keys, referenced object never candidate/deleted); real MinIO referenced special-char object preserved |
| C2-I6 pagination fail-closed | `app/storage.py`: `StorageEnumerationError` on malformed XML, missing/invalid `IsTruncated`, truncated without marker, non-advancing/duplicate marker, empty truncated page, missing Key/UploadId, invalid Size/timestamp; `app/reclaim.py::run_reclaim` cursor-cycle + duplicate detection, both enumerations exhausted before execution => whole round `incomplete`, zero delete/abort. | `test_minio_object_enum_fail_closed`, `test_minio_multipart_enum_fail_closed`, `test_minio_nonadvancing_marker_rejected` (missing marker / duplicate marker / bad XML, both classes, zero delete/abort asserted) |

## Evidence (raw outputs in `evidence/`)

- `evidence/p0c2_rev2_matrix.txt`: `tests/test_p0c2_rev2.py` + `tests/test_p0c2_artifacts.py` — **45 passed** (50MB memory deltas above, real-HTTP timeout tests).
- `evidence/p0c2_rev2_full_suite.txt`: full suite excl. pre-existing `test_postgres_integration` — **321 passed, 6 skipped** (PG-gated in that run).
- `evidence/p0c2_rev2_pg.txt`: real PostgreSQL 16.2 ephemeral DBs — **4 passed** (P0-B/C1/C2 PG files): PG-26..28, PG-29a/PG-29b dual-process, PG-30, PG-31 SIGKILL orphan, PG-32 50MB HTTP + constants recv120/idle15/total150/proc10/send120, PG-33 migration 008 backfill, up->down007->up.
- `evidence/p0c2_rev2_minio.txt`: **real MinIO** (RELEASE.2025-04-22) scenario `tests/minio_real_scenario.py` — child multipart create + part 1 then SIGKILL, enumeration, ledger reclaim abort x3 + orphan delete x1, referenced special-char object preserved, 4 ledger ops completed, intent+completed audit exactly once each. Honest note: this MinIO build does not truncate `ListMultipartUploads` at `max-uploads` nor honor markers (returned all 3), so real-server multipart continuation pagination is not proven there; client pagination loop (>=2 pages, both classes) is proven by fake-transport tests, real `ListObjectsV2` pagination ran 2 pages. Fake is not claimed as real-MinIO PASS; the real scenario is the scheme 8.7b evidence.
- Summary: `evidence/p0c2_rev2_tests.txt`. Manifest: `evidence/MANIFEST_P0C2_REV2.sha256`.

## CI / PG / MinIO status (per item, no blanket PASS)

- CI: **BLOCKED** — no GitHub workflow run available; unchanged from Revision 1, not disguised.
- PostgreSQL: **PARTIAL** — PG16.2 ephemeral scenarios above pass (incl. true dual-process PG-29a/b); coverage is the listed scenarios, not full production-equivalent PG coverage.
- Real MinIO: **PASS** for the scheme 8.7b scenario as run above, with the multipart-marker server limitation stated.
- Production: untouched. No deployment, no production migration 008, `.github/` untracked and not committed, no `.env`/secrets in snapshot.

## Snapshot

`impl-snapshot/` refreshed in full from implementation HEAD `15c16e0` via `git archive` (no `.github`, no `.env`, no secrets). Manifest: `evidence/MANIFEST_P0C2_REV2.sha256`.

Stop for independent fixed-SHA review. Production deployment/migration not authorized.
