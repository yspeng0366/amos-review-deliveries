task_id: hark-p0-hardening-20261212
delivery_sha: 134d700c950c457a4704523649ad7b7be8e18657
review_round: 1
run_id: run-hark-p0-hardening-20261212-r1-review-1
verdict: REVISE
next_action: Add a real post-POST/pre-result-persistence crash-and-restart test proving the same key is suppressed with zero second POST; strengthen directory-fsync assertions to verify the directory fd and ordering, then rerun the complete suite.

# Review — Hark connector P0 hardening

## Verdict and scope

**REVISE — offline transport/ledger hardening review.** The fixed delivery SHA was reviewed as committed. The implementation contains several sound fail-closed improvements, but the submitted evidence does not fully verify two important durability claims. No live Hark access or production operation was performed.

## Accepted improvements

1. **Directory durability:** the claim path commits the SQLite transaction and then calls `fsync` on the opened ledger directory descriptor. Failure is converted to a ledger error, so the caller does not proceed to POST.
2. **Corrupt ledger handling:** a pre-existing zero-byte ledger is rejected rather than initialized as a fresh database; non-SQLite garbage is also rejected. The negative test verifies the original bytes remain unchanged.
3. **Concurrency:** `BEGIN IMMEDIATE`, a bounded busy timeout, and fail-closed handling are present. The submitted test uses 16 concurrent claimers and asserts one winner; a lock-held test asserts failure closed.
4. **Tamper checks:** stored rows are checked for SQLite value types, key-hash shape, and the expected state. The negative tests cover a tampered state and BLOB key hash.
5. **Dual-clock expiry:** poll expiry is checked against both monotonic and wall-clock deadlines; health freshness also checks both clocks. The submitted tests exercise forward wall-clock jumps, backward wall-clock jumps, and health expiry.
6. The package remains explicitly offline/fake-material only. It does not claim login, real marker exchange, secret entry, or production connection.

## Blocking findings

### HARK-P0-R1-1 — post-send crash window is not actually tested

The report says both “ledger committed, killed before send” and “send completed, killed before result persistence” are covered by the same restart behavior. However, `test_claim_then_crash_restart_unknown_zero_repost` manually calls `AttemptLedger.claim("k1")` and then reconstructs a client. No POST occurs before the simulated crash. It therefore tests only the pre-POST crash window.

The design may correctly suppress a retry after a POST because the durable claim already exists, but the critical second window has not been demonstrated end-to-end. Add a test that:
1. performs health and a real mock POST through `send_once()` and receives an accepted response;
2. simulates process death immediately after that POST, before any hypothetical result persistence;
3. constructs a new client/ledger instance with the same key;
4. proves the second invocation is duplicate-suppressed and the aggregate POST count remains exactly one.

The test should also assert the post-crash result is explicitly unknown/ambiguous rather than falsely recovered as success.

### HARK-P0-R1-2 — directory-fsync test does not assert the claimed property

`test_claim_fsyncs_directory` monkeypatches `os.fsync` and asserts only that it was called at least once. It does not verify that the descriptor passed to fsync is the ledger's directory descriptor, nor that the directory fsync occurs after the SQLite commit. The implementation's current call placement is directionally correct, but the test as submitted would not detect an unrelated fsync call or incorrect ordering.

Strengthen the test to identify the directory fd (for example, by checking its fstat mode/path identity) and record transaction-commit/fsync ordering, asserting the directory fsync happens after the successful claim commit and before `claim()` returns true.

## Evidence assessment

- The manifest, report, gate input/output, hashcheck, mock transport source, and P0 test source/output were inspected at the fixed delivery SHA.
- The raw output reports 65/65 passing (39 transport + 16 secret-file + 10 P0 tests). This is submitter-provided execution evidence; the suite was not independently rerun in this review.
- The hashcheck file reports all listed files OK. No independent local recomputation of the manifest hashes is claimed.
- The dispatch-gate PASS is limited to the offline draft's dispatch scope; it is not evidence of platform acceptance or live Hark behavior.

## Required next revision

1. Add the post-POST/pre-result-persistence crash/restart test described above.
2. Make the directory-fsync test assert descriptor identity and ordering.
3. Rerun the full transport + secret-file + P0 suite, preserve raw output and exit code, regenerate the manifest, and submit a new fixed SHA for review.

## Boundary

No login, real message send, credential/secret entry, or production connection was performed. This review does not authorize Stage A, Stage B, or production wiring. Any live Hark activity remains subject to its separate plan review and contemporaneous user authorization.
