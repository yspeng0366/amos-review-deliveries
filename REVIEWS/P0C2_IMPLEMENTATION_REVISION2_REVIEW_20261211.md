# P0-C2 Implementation Revision 2 — Independent Fixed-SHA Review

- Review date: 2026-12-11
- Delivery repository: `yspeng0366/amos-review-deliveries`
- Fixed delivery commit: `635ce57c1ed0bca061633decca657a717a4c25f9`
- Delivery report: `P0C2_DELIVERY_REPORT.md` (blob `e4e69b6077300128c9320b214ebb49c1c8fe66e9`)
- Implementation snapshot HEAD: `15c16e0e66b3bb4d2c7af428599a5a0890576524`
- Scheme baseline: P0-C2 Revision 5, `d0b4b3a` (scheme review PASS)
- Prior review: `REVIEWS/P0C2_IMPLEMENTATION_REVISION1_REVIEW_20261211.md`
- **Verdict: REVISE — implementation acceptance not yet granted.**

## 1. Executive verdict

Revision 2 materially closes five of the six Revision 1 implementation blockers. The evidence is substantially improved: 50MB memory tests have explicit thresholds, PG-29 is now exercised by two independent OS processes, MinIO XML parsing uses a standard parser, pagination errors fail closed, and a real MinIO SIGKILL/multipart-recovery scenario is reported.

One blocking issue remains under **C2-I1**: the 10-second post-body processing budget is checked around synchronous storage operations, but those operations are not themselves bounded by the remaining processing deadline. The MinIO client has a 30-second default HTTP timeout, and a multipart upload can perform multiple HTTP requests. The route checks the budget only after `storage.put_stream()` returns. Download has the same class of gap: synchronous `storage.open_read()` can wait inside the storage client's read timeout before the next budget check. Thus a stalled storage operation can keep the request alive beyond the contractual 10 seconds.

The existing timeout tests establish cleanup and error behavior after slow work returns; they do not establish that a blocked storage read/write is interrupted at the processing deadline. This is sufficient to retain REVISE.

## 2. Blocking finding

### C2-I1-R2 — Processing deadline does not bound synchronous storage I/O

**Affected code**
- `impl-snapshot/app/p0c_artifacts.py`: `upload_artifact()`, `download_artifact()`, `_check_budget()`
- `impl-snapshot/app/storage.py`: `MinioStorage.__init__()`, `_request()`, `put_stream()`, `open_read()`

**Evidence**
1. Upload invokes `storage.put_stream(key, spool_path, size, sha)` synchronously. The next `_check_budget(proc_start)` occurs only after that call returns.
2. `MinioStorage` defaults to `timeout=30.0`; `_request()` passes this timeout to `httpx.Client`. Multipart upload performs create/upload-part/complete requests, so a single operation can outlive the 10-second processing budget. The budget is not propagated as an absolute deadline or remaining timeout to these calls.
3. Download iterates synchronous `storage.open_read()`; the MinIO implementation uses `httpx` streaming with the same client timeout. Budget checks occur after chunks are yielded, not while a blocking read is waiting.
4. The local storage test delay hook (`AMOS_TEST_PUT_DELAY_S`) sleeps synchronously. A post-operation budget check can report 503 only after the sleep has completed; it does not interrupt the operation at the deadline.
5. `test_http_processing_timeout_cleanup` injects `AMOS_TEST_PROCESS_DELAY_S` before content validation. `test_process_budget_covers_audit_and_commit` covers slow audit/commit. Neither proves a stalled `put_stream()` or `open_read()` is bounded by the remaining 10-second budget.

**Required closure**
- Propagate an absolute monotonic deadline (or remaining budget) through upload and download storage interfaces.
- Ensure every blocking storage request/read/write is actually bounded by the remaining budget; checking elapsed time only after the blocking call is insufficient. Multipart create/part/complete must share one total processing deadline, not receive a fresh 30-second allowance per request.
- Ensure timeout/cancellation has deterministic cleanup semantics: remove temporary spool data, abort or ledger any incomplete multipart upload, and leave no half-visible Artifact metadata. If the underlying synchronous call cannot be safely interrupted in-process, isolate it behind a cancellable/hard-bounded execution boundary and make recovery explicit.
- Add real-HTTP fault-injection tests for a storage write and a storage read that stall beyond the remaining budget. Assert the request terminates within the configured short test budget (with a small scheduling tolerance), and assert spool, object/multipart, DB row, and audit state are consistent. Include a multipart case so the deadline is shared across parts.

This is a contract-level blocker, not a request to expand scope.

## 3. Revision 1 blocker closure matrix

| Prior blocker | Revision 2 assessment | Evidence / remaining qualification |
|---|---|---|
| C2-I1 deadlines and cleanup | **NOT CLOSED** | Receive/idle/total and send deadline paths are implemented and raw-socket tests are supplied. However, blocking storage I/O is not bounded by the 10s processing deadline; see C2-I1-R2. |
| C2-I2 bounded-memory JSON | **CLOSED** | Incremental JSON/text validators; explicit 50MB per-MIME VmHWM assertions (<16MB); 4x50MB concurrent JSON assertion (<64MB); legacy `put(bytes)`/`get()` zero-call test. |
| C2-I3 reclaim claim gate | **CLOSED at implementation/test level; PG coverage remains PARTIAL** | Conditional DB-clock gate, short-lease renewal, expired/taken-over rejection, and heartbeat-loss propagation are present. Supplied gate tests exercise SQLite. PG-29 tests heartbeat/settle fencing, but do not directly exercise the new PostgreSQL branch of `verify_claim_for_external()`; retain this as a PostgreSQL coverage gap, not a claimed PG PASS. |
| C2-I4 true dual-process PG-29 | **CLOSED** | PG-29a/29b use independent OS processes and barrier files against the same PostgreSQL 16 database. A's expired/late heartbeat and all three result transitions report rowcount 0; B takes generation+1 and writes exactly one result audit. |
| C2-I5 XML entity/Unicode decoding | **CLOSED** | Standard `xml.etree.ElementTree` parsing; fake-transport and real MinIO evidence show special-character/Unicode keys decode correctly and the referenced object survives. |
| C2-I6 fail-closed pagination | **CLOSED** | Missing/invalid markers, malformed XML, invalid truncation state, duplicate/non-advancing markers and whole-round no-delete/no-abort behavior are covered. Fake transport proves successful multi-page object and multipart enumeration; real MinIO's multipart continuation behavior was not demonstrated by this server build and is explicitly disclosed. |

## 4. Evidence and status verification

The following are present in the fixed delivery snapshot and were inspected:

- `evidence/p0c2_rev2_matrix.txt`: **45 passed**; reported 50MB memory deltas: JSON 3.4MB, text 0.6MB, PNG 0.7MB; 4x50MB concurrent JSON 11.2MB.
- `evidence/p0c2_rev2_full_suite.txt`: **321 passed, 6 skipped** (pre-existing PostgreSQL integration test excluded; PG tests gated separately).
- `evidence/p0c2_rev2_pg.txt`: PostgreSQL 16.2 ephemeral scenarios, **4 passed**; includes PG-26..33, PG-29a/b, migration 008 upgrade/downgrade/re-upgrade and backfill evidence.
- `evidence/p0c2_rev2_minio.txt`: real MinIO RELEASE.2025-04-22 SIGKILL/multipart recovery, three multipart aborts, one orphan deletion, referenced special-character object preserved, and four ledger operations/audit pairs. The report correctly notes that this server does not truncate ListMultipartUploads or honor its markers; real multipart continuation pagination therefore remains unproven on that server.
- `evidence/MANIFEST_P0C2_REV2.sha256`: snapshot manifest present.

CI was checked independently for fixed commit `635ce57c1ed0bca061633decca657a717a4c25f9`:
- GitHub push workflow runs: **0**
- Combined status entries: **0**
- CI verdict: **BLOCKED**, not PASS.

PostgreSQL remains **PARTIAL**, as the delivery report states. Real MinIO is **PASS only for the scenario actually demonstrated**, with the multipart-continuation limitation above. No evidence indicates production deployment or execution of production migration 008; this review performed neither.

## 5. Accepted implementation retained

The following Revision 2 improvements are accepted as present in the reviewed snapshot and should be retained:
- streaming JSON/text validation and explicit large-file/concurrency memory assertions;
- DB-clock claim-generation/lease gate before reclaim external calls, plus heartbeat-loss propagation;
- independent-process PG-29a/29b fencing scenarios;
- standard XML parsing and fail-closed enumeration with duplicate/cursor-cycle detection;
- real MinIO multipart crash-recovery evidence with honest server limitations;
- upload/download spool cleanup and same-idempotency-key recovery behavior as tested.

No request is made to redo these areas absent a regression.

## 6. Scope and authorization

- **REVISE** applies only to the non-production P0-C2 implementation acceptance.
- A focused Revision 3 addressing C2-I1-R2 is authorized within the existing non-production implementation scope; return a new fixed delivery SHA and complete evidence.
- Production migration 008, production deployment, and any production database operation remain **not authorized**.
- Do not start R11, M2-1B, Provider onboarding, or unrelated phases as part of this correction.
- After the focused correction, stop for another independent fixed-SHA review.
