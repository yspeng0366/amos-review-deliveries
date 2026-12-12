task_id: hark-stageB-plan-20261212
delivery_sha: f8c267c25a33b31dca611a261931d166ebb7bbc8
review_round: 3
run_id: run-hark-stageB-plan-20261212-r3-review-1
verdict: REVISE
next_action: 修复AttemptLedger对既有SQLite表结构的fail-closed校验并补无主键/错误schema负测；统一secret文件bytes与Authorization字符串接口并补集成测试；加固目录/账本路径竞态后重新送审。

# Hark Stage B Plan Rev3 — Review

## Verdict

**REVISE — offline plan/code review only; no Stage B execution clearance.** Rev3 closes the four broad r2 findings at the design level: health-before-send is enforced, the absolute polling deadline is checked after transport returns, a persistent attempt ledger is introduced, and a fake-material secret-file component is supplied. However, two integration/security defects remain in the submitted implementation: the durable ledger trusts any pre-existing SQLite table named `attempts` without validating its schema, and the secret reader returns bytes while the transport client concatenates the secret as a string. The submitted tests do not cover either path.

No Hark login, account inspection, secret entry/read, real transport request, marker send, production wiring, or Cue operation was performed. Stage B remains unapproved. A future plan-review PASS will not itself authorize real execution; the user's separate at-the-moment confirmation and user-operated login/secret entry remain required.

## Fixed delivery inspected

- Commit: `f8c267c25a33b31dca611a261931d166ebb7bbc8`
- Plan: `parallel/HARK_STAGEB_PLAN_REV3_20261212.md`
- Implementation: `evidence/hark_stageB_transport_mock.py`, `evidence/hark_stageB_secret_file.py`
- Tests/output: `evidence/test_hark_stageB_transport_mock.py`, `evidence/test_hark_stageB_secret_file.py`, `evidence/hark_stageB_plan_rev3_tests.txt`
- Gate/integrity materials: Rev3 gate input, dispatch-gate output, manifest, and hashcheck.

## Accepted improvements

1. `send_once()` now refuses without a fresh successful health check, refuses when no ledger is configured, and durably claims the idempotency key before POST. The health success is consumed by one send attempt.
2. `poll_until()` checks the absolute monotonic deadline both before issuing a poll and after the transport returns; the equality boundary is explicitly expired.
3. The attempt ledger uses SQLite `BEGIN IMMEDIATE`, a primary-key claim in its intended schema, and a pre-dispatch commit. The tests exercise reconstruction, a subprocess duplicate, an eight-thread duplicate race, corrupt database bytes, and loose directory permissions.
4. The secret-file component implements fake-material write/read/cleanup with mode/owner/type checks, no-overwrite behavior, symlink rejection, and deletion verification.
5. The submitted test log reports 24 transport tests plus 13 secret-file tests passing, exit code 0. This is submitter-provided evidence; it was not independently rerun.

## Blocking findings

### HARK-R3-1 — Existing SQLite schema is trusted, so duplicate suppression can be bypassed

`AttemptLedger.claim()` executes `CREATE TABLE IF NOT EXISTS attempts (... key_hash TEXT PRIMARY KEY ...)` and then inserts. SQLite does not replace or validate an already-existing table when `IF NOT EXISTS` is used. If the ledger file is a valid SQLite database containing an `attempts` table without the required primary key/unique constraint (or with an incompatible schema), each claim can insert another row for the same key and return `True`. That allows a second POST for a key that should be permanently suppressed. The current corruption test covers unreadable database bytes, not a structurally valid but wrong schema.

**Required:** validate the existing table's exact columns, primary-key/unique constraint, and relevant database metadata before every claim (or initialize/validate under an equally safe one-time schema migration that fails closed). Add a fixture database with `attempts(key_hash TEXT, state TEXT)` and no uniqueness constraint; the second claim must fail closed with zero POST. Also test wrong column names/types and an incompatible schema version.

### HARK-R3-2 — Secret-file reader and transport client have incompatible value types

`read_secret()` returns `bytes`. `OfflineClient._call()` builds the header using `"Bearer " + secret`, which requires `secret` to be a string. Passing the provided secret-file reader directly as `secret_provider` therefore raises `TypeError` before the transport call; that exception is not converted into a fail-closed `TransportError` by the current code path. The transport tests use a string-returning lambda, while secret-file tests test the reader in isolation, so the integration mismatch is invisible.

**Required:** define one explicit interface: either have the reader return a validated string under a documented encoding, or decode bytes in a narrowly defined client boundary with strict error handling. Validate nonempty type/value before constructing headers; all invalid values must fail closed without leaking content or issuing a request. Add an integration test wiring `read_secret` into `OfflineClient`, plus wrong-type and invalid-encoding negative tests.

### HARK-R3-3 — Path checks are vulnerable to check/use races

The ledger and secret-file implementations use path-based `lstat()/lexists()` checks followed by later path-based `open()`, SQLite connect, `link()`, or `unlink()`. An attacker able to mutate the containing directory between those operations can replace a checked path with a symlink or different file before use. The current tests cover static symlink cases, not replacement between check and use.

**Required:** anchor operations to an already-open directory file descriptor and use descriptor-relative operations with no-follow/exclusive flags where supported; otherwise explicitly constrain the threat model and make the directory ownership/permissions and no-concurrent-writer assumptions enforceable. Add race-oriented tests where practical. This is especially important because the implementation presents symlink rejection as a security property.

## Non-blocking / still-gated items

- The real endpoint, auth carrier, and session shape remain unverified; the plan correctly treats them as assumptions and requires offline contract revision if shape differs.
- Process argument/environment hygiene, debug/core-dump policy, and backup exclusion remain explicitly unimplemented gates. They must be implemented and verified before any real secret is entered.
- The plan correctly says user-present login and user-operated secret entry; reviewer must not receive credentials.
- The Stage A graded conclusion remains unchanged: operator report plus thread screenshot evidence; platform-level task/session binding unverified.

## Evidence grading and limitations

- Static inspection was performed against the exact delivery commit above.
- The 37 passing tests, manifest, hashcheck, and dispatch-gate output are submitter-provided evidence. No independent test rerun or SHA-256 recomputation is claimed.
- The secret-file implementation was reviewed statically; no real secret was read or handled.
- No external Hark or production operation was performed.

## Required resubmission

Fix HARK-R3-1 through HARK-R3-3, add the integration and negative tests, preserve the no-real-execution boundary, and submit a new fixed commit for review.
