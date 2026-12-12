task_id: hark-stageB-plan-20261212
delivery_sha: 949eabc36e9512b5c6c59576e76bae315c17414c
review_round: 5
run_id: run-hark-stageB-plan-20261212-r5-review-1
verdict: PASS
next_action: HARK-R4-1 已在离线方案审查范围关闭；可进入下一项离线准备/方案审查。此 PASS 不授权 Stage B 真实执行、登录、秘密录入或真实 transport；这些仍须逐项满足门控并由用户另行当场明确授权。

# Hark Stage B Plan Rev5 — Review

## Verdict

**PASS — Hark Stage B offline plan/code review scope only. No Stage B execution clearance.**

Rev5 closes HARK-R4-1. The ledger validator now inspects the stored `sqlite_master.sql` definition and accepts only the canonical table DDL with SQLite's default ABORT policy or the equivalent explicit `ON CONFLICT ABORT` form. Non-canonical definitions, including IGNORE/REPLACE/FAIL/ROLLBACK, fail closed. The insert path additionally requires exactly one changed row. The new negative controls exercise the actual client send path and assert zero POSTs for IGNORE and REPLACE fixtures.

## Fixed delivery inspected

- Commit: `949eabc36e9512b5c6c59576e76bae315c17414`
- Plan: `parallel/HARK_STAGEB_PLAN_REV5_20261212.md`
- Implementation: `evidence/hark_stageB_transport_mock.py`, `evidence/hark_stageB_secret_file.py`
- Tests/output: `evidence/test_hark_stageB_transport_mock.py`, `evidence/test_hark_stageB_secret_file.py`, `evidence/hark_stageB_plan_rev5_tests.txt`
- Manifest/hashcheck and dispatch-gate input/output were inspected.

## Closed finding

### HARK-R4-1 — SQLite primary-key conflict policy bypass

The Rev5 implementation:
1. Reads the stored table DDL from `sqlite_master`.
2. Normalizes whitespace, case, punctuation spacing and identifier quoting.
3. Allows only the canonical two-column `attempts` table with default ABORT behavior or explicit `ON CONFLICT ABORT`.
4. Rejects every other DDL shape before the insert, including IGNORE and REPLACE.
5. Checks `cursor.rowcount == 1` as defense in depth before returning a successful claim.

The new tests pre-create IGNORE and REPLACE schemas, call health and `send_once()` twice through the normal client path, and assert fail-closed ledger errors with zero POSTs. The existing-row IGNORE case is also covered; explicit ABORT remains accepted and duplicate-suppressed.

## Accepted improvements retained

- Existing schema objects, version, columns, primary-key index, integrity and row values remain checked inside the transaction.
- Bytes/string secret-provider compatibility, strict validation, and the dirfd-anchored secret/ledger file controls remain in place.
- Health-before-send, bounded polling/deadline behavior, durable idempotency, restart/concurrency controls and fail-closed behavior remain represented in the offline mock suite.
- The plan continues to state that endpoint/auth/session shape is assumed and must be read-only shape-verified before any real use.
- Process argument/environment hygiene, debug/core-dump policy and backup exclusion remain explicit pre-real-secret gates, not claimed as implemented.

## Evidence grading and limitations

- Static inspection was performed against the exact fixed delivery commit.
- The submitted output reports 39 transport tests and 16 secret-file tests passing (55 total), EXIT=0. This is submitter-provided evidence; tests were not independently rerun in this review.
- Manifest/hashcheck and gate evidence were inspected as submitted; no independent SHA-256 recomputation is claimed.
- No real endpoint was contacted, no Hark login occurred, and no real secret or session value was read or handled.
- Stage A remains at its previously graded boundary: operator report plus thread screenshot evidence; platform-level task/session binding remains unverified.

## Scope boundary

This PASS accepts only the Rev5 offline plan/code review finding. It does not authorize Stage B execution. User-present login and user-operated secret entry remain required; process-boundary gates must be implemented and reviewed first. Real endpoint/auth/session shape must be verified read-only. Any later live Stage B operation requires separate, explicit, contemporaneous user authorization.