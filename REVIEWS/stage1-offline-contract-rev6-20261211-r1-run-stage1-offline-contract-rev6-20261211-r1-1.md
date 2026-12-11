task_id: stage1-offline-contract-rev6-20261211
delivery_sha: 051e2e6f359fa906fb4701e48268ae9cf9bb38f8
review_round: 1
run_id: run-stage1-offline-contract-rev6-20261211-r1-1
verdict: REVISE
next_action: Fix the conftest preloaded-stage1_integration bypass, provide a genuinely green combined run, and correct the report/evidence mismatch.

# Stage 1 Offline Contract Rev6 — Review 1

## Verdict

**REVISE.** The Rev5 forged-attestation flaw is materially addressed in the main bootstrap: `orchestration/stage1_integration.py` now rejects every already-present `orchestration` entry in `sys.modules`, with no marker-based exception. However, two blockers remain in the exact delivery at `051e2e6f359fa906fb4701e48268ae9cf9bb38f8`.

## Accepted changes

1. **Rev5 S1-R5-R1 main-path fix:** `_bootstrap_orchestration()` checks for `"orchestration" in sys.modules` and fails closed before dependency discovery/import. It no longer treats any in-process attestation marker as proof.
2. **Cold-start pin verification remains before dependency execution:** candidate roots are located by file existence, the five pinned dependency files are hashed, and only then is the verified root placed first on `sys.path` and `orchestration` imported.
3. **Forged orchestration-attestation test:** the updated subprocess test plants `amos_stage1_attestation`, preloads `orchestration`, and asserts that Stage1 rejects the preloaded package.
4. **Targeted evidence:** `evidence/stage1_targeted.txt` records 105 passed, 28 subtests passed, exit_status=0. This is delivery-reported evidence; it was not independently rerun during this review.

## Blocking findings

### S1-R6-R1 — conftest can be bypassed by a preloaded stage1_integration module

At this fixed SHA, root `conftest.py` inserts the checkout paths and then performs an ordinary `import stage1_integration`. Python's import machinery returns an existing `sys.modules["stage1_integration"]` entry without executing the pinned bootstrap module. Thus code loaded before this conftest (for example, startup/plugin code within the stated early-code threat model) can plant a fake `stage1_integration`; conftest then appears to have completed its verification step while no pin verification ran. Subsequent test imports can load `orchestration` without the intended bootstrap having executed.

The Rev6 test only forges `amos_stage1_attestation` and preloads `orchestration`; it does not plant `stage1_integration` and exercise the actual conftest path. This leaves a closely related import-cache bypass at the trust boundary Rev6 is intended to close.

**Required:** make the pytest bootstrap robust against a preloaded `stage1_integration` (do not rely on a normal import that can be satisfied from `sys.modules`), or explicitly narrow and document the threat model so that no untrusted code can execute or preload modules before the root conftest. Add a subprocess regression test that preloads a fake `stage1_integration`, runs/imports the actual root conftest, and proves dependency verification still occurs before any `orchestration` code executes. Also cover a forged `orchestration` preload through the real conftest entry path.

### S1-R6-R2 — combined test evidence is red, contrary to the report

The exact `evidence/stage1_combined.txt` at this SHA is not a successful run. It records:

- `1 failed, 598 passed, 276 subtests passed`
- `FAILED watcher/tests/test_runner_state_rev2.py::LegacyMigration::test_concurrent_first_upgrade_no_race`
- `OperationalError('database is locked')`
- `exit_status=1`

But Revision 6 in `parallel/STAGE1_OFFLINE_CONTRACT_REPORT.md` says combined 599 passed / 276 subtests / exit 0. The raw evidence is authoritative for the captured run and directly contradicts that claim. Although the failing test is in the watcher migration lane rather than Stage1's targeted suite, the advertised combined regression gate did not pass.

**Required:** provide a fresh, complete combined run with exit status 0 (or accurately scope and justify a separately approved gate if the combined suite is not a required gate); preserve the failing run as historical evidence rather than overwriting it, and update the report to match the exact raw outputs. Do not label the current combined run green.

## Evidence and scope notes

- The targeted output is 105 passed / 28 subtests / exit 0.
- The combined output is 598 passed / 1 failed / 276 subtests / exit 1.
- The report's combined 599-pass claim is therefore unsupported by the supplied raw file.
- Test counts and environment output are delivery-reported; this reviewer did not independently execute the test suite.
- The manifest at this SHA lists hashes for the revised integration module, tests, conftest, report, and evidence. Manifest presence does not cure the contradictory combined test result or the conftest import-cache bypass.

## Scope boundary

This review concerns the Stage 1 Mock/offline contract and its supplied evidence only. The accepted cold-start bootstrap design does not establish restart-safe provider idempotency; the report continues to disclose that limitation. No production wiring, deployment, Cue injection, real account, production credential, or production-readiness approval is granted. Those remain outside this review and require separate explicit user authorization and a separate taskbook.

