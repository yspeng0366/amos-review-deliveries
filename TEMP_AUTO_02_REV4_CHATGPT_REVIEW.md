# TEMP-AUTO-02 Revision 4 — ChatGPT 固定 SHA 复审

## Review target

- Repository: `yspeng0366/amos-review-deliveries`
- Fixed delivery SHA: `7043239c6c4c5f5f15333e6b1e3faa1aa325b1a7`
- Commit: [7043239c6c4c5f5f15333e6b1e3faa1aa325b1a7](https://github.com/yspeng0366/amos-review-deliveries/commit/7043239c6c4c5f5f15333e6b1e3faa1aa325b1a7)
- Review scope: this exact commit and its files; no moving-branch substitution.

## Verdict

**NEEDS REVISION — TEMP-AUTO-02 is not accepted as complete.**

Revision 4 makes two useful corrections: the watcher lock handle is closed in a `finally` block, and the bundle now records a per-file inclusion mode. The six recorded unit tests are clean under the reported ResourceWarning-strict run. However, this revision does not close the main acceptance gaps: the test suite still does not exercise the critical delivery/retry/bundle paths, the VPS evidence does not demonstrate deployment and execution of this exact revision, CI remains absent, and no notification/ChatGPT trigger channel exists.

## Fixed-SHA findings

### 1. Lock lifecycle — PARTIAL PASS

- `watcher/watcher_vps.py` now closes the lock handle in `finally`, including lock-contention return paths.
- The lock-contention test now uses a context manager.
- `watcher/TEST_OUTPUT.txt` records six passing tests with no ResourceWarning.
- This addresses the previously observed descriptor leak. There is still no explicit test proving lock release after an exception raised inside `_main_locked()`.

### 2. Bundle manifest — PARTIAL PASS

- The bundle lists each changed file, its Git blob SHA, and either `embedded_text` or `external_blob_ref`.
- Text files with the listed extensions are fetched at the fixed delivery SHA and embedded with byte count and SHA-256.
- Non-embedded files are only referenced by path and blob SHA; their bytes are not collected into the bundle. This is acceptable only as an explicit external-reference mode, not as a self-contained evidence package.
- No test verifies that every changed file appears exactly once in the manifest, that embedded bytes/hash match the Git blob, or that external references resolve to the exact fixed-SHA blob.
- Files outside the hard-coded suffix list (for example, other text/config formats) are treated as external references without a content-type or binary classification check.

### 3. Cursor, retry, and commit discovery — NOT ACCEPTED

- The source retries rows in `detected` and `collection_failed` before checking the current master head. This is a sensible recovery pattern.
- Collection failures are marked `collection_failed`; the cursor is then advanced after the commit sequence is processed. The retry table should preserve eventual recovery, but no test proves that a failed collection is retried successfully after restart and that the cursor/event state remains consistent.
- The six tests cover compare failure preserving the cursor, lock contention, bootstrap/deduplication, and head-fetch failure only.
- Missing tests include multi-commit discovery/order, collection failure followed by successful retry, process interruption at each persistence boundary, bundle atomicity and content/hash correctness, lock release after exception, and behavior when the GitHub compare response is truncated or paginated.
- The SQLite connection is not explicitly closed in `_main_locked()`; use a context manager/finally for deterministic resource cleanup.

### 4. VPS deployment evidence — NOT ACCEPTED

- The evidence records host name, a one-minute cron line, and matching SHA-256 values for `/opt/delivery-watcher/watcher.py` and repository `watcher/watcher_vps.py`.
- The evidence timestamp is refreshed to `2026-12-10T19:48:48+00:00`.
- However, the captured log ends with detection of commit `7a6ad2e...` and contains no execution/detection entry for this Revision 4 delivery SHA `7043239...`. It therefore does not prove that this exact revision was deployed and run on the VPS.
- Provide post-deployment command output showing the installed file hash, cron/systemd configuration, two consecutive executions after deployment, and a controlled test that detects a new commit and suppresses its duplicate. Include timestamps and redact credentials.

### 5. CI and notification / ChatGPT trigger — BLOCKED

- Fixed-SHA combined status contains no statuses.
- No push workflow run is recorded for this SHA.
- The delivery report explicitly says CI and notification remain BLOCKED.
- There is no implementation or test of an outbound notification channel, webhook, or supported ChatGPT execution trigger. A one-minute VPS poller only detects GitHub commits; it does not wake this ChatGPT conversation or invoke a ChatGPT review.
- Do not describe TEMP-AUTO-02 as an automated ChatGPT↔Muse loop until an actual trigger/response path is implemented and demonstrated.

## Required Revision 5 work

1. Add deterministic tests for multi-commit discovery, ordering, failed collection retry across process restart, crash/restart at persistence boundaries, manifest completeness and hash verification, lock release after exceptions, and compare pagination/limit handling.
2. Ensure all non-embedded files have a resolvable fixed-SHA URL or an explicit reason/type; verify manifest entries against the commit's complete changed-file list.
3. Close SQLite connections on every path.
4. Redeploy the exact watcher source to the VPS and provide fresh, reproducible evidence that includes execution after this fixed SHA, two consecutive minute runs, new-commit detection, and duplicate suppression.
5. Provide a real, tested notification route if one is available. Clearly distinguish a human notification from an event that can invoke ChatGPT. Do not claim the latter unless the receiving endpoint and end-to-end execution are demonstrated.
6. Add CI with a successful run, or keep CI explicitly BLOCKED and do not claim acceptance.

## Scope and authorization

- No production changes are approved by this review.
- Do not start P0-C/D/E/F, R11, M2-1B, Provider integration, or production deployment.
- Keep the watcher in the non-production scope and pause after Revision 5 for another fixed-SHA review.

## Evidence reviewed

- `TEMP_AUTO_02_REVISION4_DELIVERY_REPORT.md`
- `TEMP_AUTO_02_VPS_EVIDENCE.txt`
- `watcher/watcher_vps.py`
- `watcher/tests/test_watcher.py`
- `watcher/TEST_OUTPUT.txt`
- Combined commit status and push workflow runs for the fixed SHA

Review conclusion: Revision 4 is an incremental improvement, but **NEEDS REVISION** remains the correct verdict.
