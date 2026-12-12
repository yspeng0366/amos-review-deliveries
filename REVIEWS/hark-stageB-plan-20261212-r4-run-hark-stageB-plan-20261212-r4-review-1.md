task_id: hark-stageB-plan-20261212
delivery_sha: 61adda7e466073da1855f43ac062f8d56c120a57
review_round: 4
run_id: run-hark-stageB-plan-20261212-r4-review-1
verdict: REVISE
next_action: AttemptLedger 必须验证主键冲突策略为 ABORT/默认拒绝；现有列/索引检查未识别 ON CONFLICT IGNORE 或 REPLACE，它们可使重复 claim 返回成功并再次 POST。增加两种预置 SQLite schema 的跨两次 claim 零 POST 负测，再送审。

# Hark Stage B Plan Rev4 — Review

## Verdict

**REVISE — offline plan/code review only; no Stage B execution clearance.** Rev4 substantially addresses the three Rev3 findings: it validates the existing ledger's table/column/index shape, provides bytes/string secret integration with strict validation, and anchors filesystem operations to directory descriptors with identity checks. The submitted tests report 51 passing cases across transport and secret-file components.

One security-critical ledger-schema bypass remains. The validator checks table columns, primary-key index shape and row values, but does not inspect or constrain SQLite's primary-key conflict-resolution policy. A pre-existing table declared with `PRIMARY KEY ON CONFLICT IGNORE` or `PRIMARY KEY ON CONFLICT REPLACE` has the same `table_info` and `index_list` shape as the expected schema and can pass the current validator. On a duplicate key, IGNORE makes the INSERT a no-op without raising `IntegrityError`, while REPLACE replaces the existing row; in both cases `claim()` can return `True` and authorize another POST for a key already recorded. The core exactly-once guard therefore remains bypassable by a structurally valid but semantically incompatible SQLite schema.

## Fixed delivery inspected

- Commit: `61adda7e466073da1855f43ac062f8d56c120a57`
- Plan: `parallel/HARK_STAGEB_PLAN_REV4_20261212.md`
- Implementation: `evidence/hark_stageB_transport_mock.py`, `evidence/hark_stageB_secret_file.py`
- Tests/output: `evidence/test_hark_stageB_transport_mock.py`, `evidence/test_hark_stageB_secret_file.py`, `evidence/hark_stageB_plan_rev4_tests.txt`
- Manifest/hashcheck and dispatch-gate input/output were also inspected.

## Accepted improvements

1. The ledger now validates existing user objects, schema version, column order/types/nullability, primary-key index metadata, quick_check and existing row values before claiming. The checks run under `BEGIN IMMEDIATE`.
2. The client accepts bytes or strings through one explicit secret boundary, strictly decodes UTF-8, rejects empty/invalid/non-visible-ASCII values, and fails closed before transport calls. Integration tests connect both `read_secret()` and `read_secret_str()` to the client.
3. The secret-file module uses an anchored directory fd and dir_fd-relative file operations, no-follow/exclusive creation, atomic no-overwrite linking, descriptor-based ownership/mode checks, and cleanup verification.
4. The ledger opens and validates its containing directory and file with descriptor-relative operations and rechecks device/inode identity around SQLite use. The report explicitly documents the remaining owner-only-directory assumption and leaves process environment/argument hygiene, crash/debug dumps and backup exclusion as pre-real-secret gates.
5. Poll deadline, health-before-send, durable idempotency, restart and concurrency controls from prior rounds remain present.
6. Submitted tests report 35 transport tests and 16 secret-file tests passing, EXIT=0. This is submitter-provided evidence only; it was not independently rerun.

## Blocking finding

### HARK-R4-1 — SQLite conflict policy can bypass duplicate suppression

`AttemptLedger._validate_schema()` checks:
- user objects equal one `attempts` table;
- `PRAGMA table_info(attempts)` matches the expected two columns;
- `PRAGMA index_list(attempts)` contains one unique primary-key index on `key_hash`;
- integrity and existing-row sanity.

It does not inspect the original table DDL or otherwise establish the primary-key conflict algorithm.

SQLite permits the same apparent column and primary-key metadata with different conflict policies, for example:

```sql
CREATE TABLE attempts (
  key_hash TEXT PRIMARY KEY ON CONFLICT IGNORE,
  state TEXT NOT NULL
);
```

and the equivalent `ON CONFLICT REPLACE` form. Both retain the column and PK-index metadata checked by the validator. For a duplicate key:
- `IGNORE` suppresses the insert without raising an exception; the current code then reaches COMMIT and returns `True`.
- `REPLACE` replaces the existing row and also returns successfully.

Since `OfflineClient.send_once()` interprets `True` as ownership of the one permitted attempt, either schema can permit a second POST for the same idempotency key.

**Required:** validate the effective conflict policy, preferably by validating a canonical/strict table definition or an equivalent schema contract that rules out IGNORE/REPLACE and any other non-aborting conflict behavior. Add prebuilt valid SQLite fixtures using both IGNORE and REPLACE; for each fixture, repeated claims must fail closed and produce zero POSTs. Do not rely solely on `IntegrityError` handling, because IGNORE does not raise it.

## Non-blocking / still-gated items

- Real endpoint, auth carrier and session shape remain assumptions; no real endpoint was contacted.
- Process argument/environment hygiene, debug/core-dump policy and backup exclusion remain unimplemented explicit gates before any real secret is entered.
- User-present login and user-operated secret entry remain required. The reviewer did not receive or handle credentials.
- Stage A remains at its graded boundary: operator report plus thread screenshot evidence; platform-level task/session binding unverified.

## Evidence grading and limitations

- Static inspection was performed against the exact fixed delivery commit.
- The 51 passing tests, manifest, hashcheck and dispatch-gate output are submitter-provided evidence. No independent test rerun or SHA-256 recomputation is claimed.
- No real secret was read or handled, no Hark login or transport request was made, and no production/Cue operation was performed.

## Required resubmission

Fix HARK-R4-1, add both conflict-policy negative controls exercising the actual `AttemptLedger.claim()` and `send_once()` path with zero POST assertions, preserve the no-real-execution boundary, and submit a new fixed SHA.
