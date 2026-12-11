task_id: stage1-offline-contract-20261211
delivery_sha: 6d092b75cbee8e714a94f50bed7230a2f5321fdc
review_round: 1
run_id: run-stage1-offline-contract-20261211-r1-1
verdict: REVISE
next_action: Pin and verify every imported orchestration dependency to immutable commits, attach raw outputs for all claimed test suites, and clarify the process-restart/idempotency boundary before resubmitting Stage 1.

# Review — Stage 1 Offline Contract R1

## Scope and fixed revision

Reviewed only commit `6d092b75cbee8e714a94f50bed7230a2f5321fdc`:
- `parallel/STAGE1_OFFLINE_CONTRACT_REPORT.md` — blob `01bfebe204bafa937a4bd5e024c5109839fe99d8`
- `evidence/stage1_tests.txt` — blob `acd0565c5a64e8d298ecb5ade17e32d442fc9b97`

The delivery commit also adds:
- `orchestration/stage1_integration.py` — blob `40114239a3871b838165c80276b6da31c4a3fd42`
- `orchestration/test_stage1_integration.py` — blob `f25bbf57f011e1aff27fe203f3a249c444c6cd8e483b6c32e46aa79875e05101`
- `orchestration/test_stage1_persistence.py` — blob `f7e582d8f91795be40c073ece89754c5445748cab786fb4c31e114da72bb5f9b`
- `evidence/MANIFEST_STAGE1.sha256` — blob `5817e71124e3066ea9f984c8e51303a1ab868db6`

No moving branch was used.

## Verdict

**REVISE — Stage 1 offline contract/integration is not accepted yet.**

The implementation shows substantial useful coverage and the reported test output is internally plausible for the orchestration subset, but the delivery does not yet provide a reproducible, immutable dependency baseline or raw evidence for all test totals claimed.

## Blocking findings

### S1-R1 — Imported implementation dependencies are not pinned to immutable revisions

`stage1_integration.py` imports `orchestration.bounded`, `adapter_contract`, `context_fingerprint`, and `quota_selector`. Its bootstrap first accepts any already-importable `orchestration` package; otherwise it searches `AMOS_ORCHESTRATION_PARENT`, ancestors of the file, and `~/workspace/amos-review-deliveries`. It does not verify the selected repository root, Git commit, module hashes, or expected source versions.

The report says these are previously accepted public interfaces, but does not enumerate the exact dependency commit SHAs or prove which checkout the test run imported. Thus the same Stage 1 delivery SHA can execute against different implementations depending on Python path and local workspace state. The manifest hashes only the newly added Stage 1 files/report/test output; it does not bind the imported dependency source files.

**Required:** record the exact dependency repository, commit SHA, checkout root, and source-file hashes for every imported module; make bootstrap fail closed when the resolved checkout/revision differs from that allowlist (or vendor/pin the dependencies in an equally reproducible way). Add a test proving an unexpected import path/revision is rejected.

### S1-R2 — Claimed test totals do not have corresponding raw outputs in the delivery

The report claims:
- Stage1 targeted: 97 passed / 28 subtests;
- orchestration suite: 309 passed / 145 subtests;
- orchestration + channel + watcher: 591 passed / 276 subtests.

The only raw output file, `evidence/stage1_tests.txt`, contains **309 passed, 145 subtests**. The delivery commit diff likewise shows that same 309-test output. There is no raw stdout/stderr and exit status for the 97-test targeted run or the 591-test combined run, and no manifest entries for separate raw outputs. Therefore only the 309/145 claim is directly evidenced by the supplied raw output; the other totals remain report-only.

**Required:** attach the exact command, environment/version, raw output, and exit status for both the targeted 97-test run and combined 591-test run, then include their paths and hashes in the manifest. Keep reported versus independently reproduced status explicit. This review did not independently execute the test suites.

## Important boundary clarification

### S1-R3 — Restart/multi-instance idempotency is process-local, not durable

The report correctly states that the completed-output cache and idempotency registry are per `Stage1Integration` instance, and that `QuotaSelector` is pure in-memory with no persistence. The deduper's SQLite ledger protects context-delivery deduplication, but it is not itself a durable record of provider submission/terminal state. After a process restart with a fresh quota selector, the prior in-memory assignment/history is absent; the deduper may return a reference decision while the integration proceeds to create an adapter and submit again.

This is not a request to implement Stage 2 PostgreSQL/multi-instance work in Stage 1. It is a required accuracy/scope correction: do not describe provider resubmission as prevented across process restarts unless a shared durable submission ledger is actually present. Document that the current guarantee is limited to the lifetime/shared state of the relevant selector and integration instance, and explicitly defer crash/restart-safe provider idempotency to its separately gated stage. Add a focused test or limitation statement demonstrating this boundary.

## Accepted observations

- The integration is composed through public APIs and defaults to a deterministic MockTransportAdapter.
- The code places quota reservation before context delivery and provider submission, checks the gate again before submission, validates adapter identity/transitions, and fails closed on ambiguous adapter outcomes.
- The persistence report is candid that migration is non-transactional and describes fail-closed partial-migration recovery; it also correctly states that quota selection itself is not persisted.
- The Stage 1 report preserves the offline/no-credentials/no-Cue/no-production boundary. This review grants no Cue injection, production wiring, deployment, real-account, or credential authorization.

## Test evidence interpretation

The checked-in raw file establishes the reported orchestration subset result of 309 passed / 145 subtests in 8.73 seconds. It does not establish the 97-test targeted or 591-test combined totals. All test counts remain delivery-reported; none were independently rerun for this review.

## Final disposition

**REVISE.** Close S1-R1 and S1-R2 with immutable dependency provenance and complete raw test evidence. Correct and test the S1-R3 process-restart guarantee boundary. Then submit a new fixed-SHA delivery for review. Stage 1 is not accepted by this review; Stage 2 and all production/Cue permissions remain separately gated.
