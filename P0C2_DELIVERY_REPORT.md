# P0-C2 Implementation Delivery

- Implementation HEAD: `a54f701` (parent `ba14132` P0-C1 PASS baseline)
- Scheme: `P0C2_SCHEME.md` Revision 5 (`d0b4b3a`), review PASS `87c9058`; user approved non-production implementation 2026-12-11.
- CI: **BLOCKED** (no workflow run). PostgreSQL: **PARTIAL**. Non-production; no deployment, no production migration.

## Implemented (scheme §1/§6/§7)
1. `POST /muse/v1/tasks/{task_id}/artifacts` (`app/p0c_artifacts.py`): pure-ASGI auth-before-body middleware (401/410/403 + rate + Content-Length 413 precheck, denied audit fail-closed, no body consumed on reject), spool receive (120s/idle-15s, 50MB hard cap, global 4 / per-principal 2 slots), magic whitelist (§3.3), seven-tuple + idempotency inside task row lock (Q1 claimed allowed, Q2 replay re-validates lease), `put_stream` storage write in txn, owner/execution/uploader persisted, audit outbox same txn.
2. Migration `008`: artifact owner/idempotency/execution/uploader columns, deterministic owner backfill (NULL stays NULL), partial unique `(task_id,idempotency_key)`, `artifact_reclaim_ops` ledger + two partial unique indexes; up→down007→up verified on PG16.
3. Storage (`app/storage.py`): `put_stream` (Local tmp+fsync+rename; MinIO S3 multipart 8MB parts, complete/abort, HEAD size check), `open_read` chunked, `list_keys`/`list_incomplete_multipart` paginated, `abort_multipart` outcome classification. Legacy `put/get` unused on Muse/ChatGPT paths (asserted).
4. Reclaim (`app/reclaim.py`): dual enumeration fail-closed, ≥1h age, intent+audit same txn before delete/abort, claim generation fencing + heartbeat + unexpired-lease conditional settle (R11, DB `clock_timestamp()` on PG), subprocess external call 20s hard timeout, retryable backoff, report counts. Manual CLI/function only.
5. Result `artifacts[]` binding validation 422 (in-lock); ChatGPT download `GET /chatgpt/v1/artifacts/{id}/download` verify-then-send spool, owner dual-consistency 404, RFC5987 disposition; list fields + cursor pagination; transfer syncs artifact owner same txn.
6. Contract addendum merged into V3 §5.0 (this commit).

## Evidence (`evidence/p0c2_tests.txt`)
- SQLite C2 matrix: 13 passed. Full suite: 289 passed, 6 skipped (PG gated; pre-existing `test_postgres_integration` excluded as before).
- Real PG16.2 ephemeral: PG-26..33 PASS (concurrent idempotency both SHA cases, cancel race, R11 dual-worker, partial index, SIGKILL orphan reclaim, 50MB HTTP, migration backfill + up→down→up); P0-B/C1 PG regression also PASS (4 PG test files total).
- Honest gaps: real MinIO server unavailable locally — multipart/list/abort verified against in-memory S3-semantics fake, real-MinIO item **BLOCKED** not PASS. CI **BLOCKED**. PG **PARTIAL**.

## Snapshot
`impl-snapshot/` refreshed from implementation HEAD `a54f701` (git archive; no `.github`/`.env`/secrets). Manifest: `evidence/MANIFEST_P0C2.sha256`.

Stop for independent fixed-SHA review. Production deployment/migration not authorized.
