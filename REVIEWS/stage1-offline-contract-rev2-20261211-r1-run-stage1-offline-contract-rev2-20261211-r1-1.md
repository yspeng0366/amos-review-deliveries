task_id: stage1-offline-contract-rev2-20261211
delivery_sha: 23521f7ebe557955a7752ed6b0973c878f7227ce
review_round: 1
run_id: run-stage1-offline-contract-rev2-20261211-r1-1
verdict: REVISE
next_action: Move dependency hash verification ahead of importing orchestration modules, and add a regression test proving mismatched dependency code is never imported or executed.

# Stage 1 Offline Contract Rev2 — Review

## Verdict

**REVISE — Stage 1 offline contract/integration is not accepted yet.** The review is against immutable delivery commit `23521f7ebe557955a7752ed6b0973c878f7227ce`, not the moving branch.

Rev2 substantially addresses the three findings from the prior review:
- The report now identifies the dependency repository and exact base commit, and records SHA-256 pins for five dependency files.
- The manifest includes the Stage 1 implementation, tests, dependency files, report, and all three raw test-output files.
- The restart limitation is now explicit, and a focused test demonstrates that a fresh integration/quota-selector instance can submit again after restart even when the context deduper returns a reference decision.

One blocking defect remains in the dependency pin enforcement.

## Blocking finding

### S1-R2-R1 — Dependency modules execute before their hashes are verified

In `orchestration/stage1_integration.py`, the import sequence is:

1. `_bootstrap_orchestration()` locates or accepts an importable `orchestration` package.
2. The module imports `orchestration.adapter_contract`, `orchestration.bounded`, `orchestration.context_fingerprint`, and `orchestration.quota_selector`.
3. Only after those imports does it define and call `verify_dependency_pins()`.

Consequently, Python executes the selected dependency modules before the SHA-256 checks run. If an unexpected checkout or altered dependency is selected, its module-level code has already executed by the time the mismatch raises `ImportError`. The implementation therefore detects a mismatch after import; it does not provide the claimed fail-closed-before-use behavior.

The current tests do not catch this ordering defect:
- `DependencyPinTests.test_tampered_dependency_rejected` calls the verifier directly against a copied directory after the normal dependency imports have already happened.
- `test_missing_dependency_rejected` likewise tests the helper, not the import/bootstrap path.
- No test demonstrates that a mismatched dependency is rejected before any dependency module code executes.

**Required correction:** resolve the candidate package root during bootstrap, verify all pinned files at that root before importing any `orchestration.*` module, and only then perform the imports. Add an isolated subprocess or equivalent regression test with a deliberately mismatched dependency containing a module-level execution sentinel; assert import fails and the sentinel is not triggered. Ensure the verified root is the same root from which the imported modules are loaded.

## Prior findings reassessed

### S1-R1 — Dependency provenance and unexpected import path

**Partially addressed; remains blocked by the ordering defect above.** The source now records:
- repository: `yspeng0366/amos-review-deliveries`
- dependency commit: `7516162b8c097b0b5239955ec8e1eb3aaf93d4e8`
- SHA-256 pins for `__init__.py`, `adapter_contract.py`, `bounded.py`, `context_fingerprint.py`, and `quota_selector.py`.

The five hashes are also represented in `evidence/MANIFEST_STAGE1.sha256`. This is materially better provenance than Rev1, but cannot be accepted as an import-time fail-closed guard until verification precedes imports.

### S1-R2 — Raw test outputs

**Closed at the artifact/evidence-inventory level.** The fixed delivery contains:
- `evidence/stage1_targeted.txt`: command, Python 3.12.3, pytest 9.2.0, 101 passed / 28 subtests, exit status 0.
- `evidence/stage1_tests.txt`: command, Python 3.12.3, 313 passed / 145 subtests, exit status 0.
- `evidence/stage1_combined.txt`: command, Python 3.12.3, 595 passed / 276 subtests, exit status 0.

All three paths appear in `evidence/MANIFEST_STAGE1.sha256`. The report's Rev2 counts match these raw outputs. These are delivery-provided records; **I did not independently rerun the test commands** and do not represent the counts as independently reproduced.

### S1-R3 — Restart/multi-instance idempotency boundary

**Closed as a Stage 1 scope/documentation issue.** The Rev2 report now explicitly says provider-submission idempotency is not restart-durable: the SQLite context deduper only prevents duplicate context delivery; it is not a durable provider-submission/terminal-state ledger. The new `RestartBoundaryTests.test_fresh_instance_resubmits_after_restart` uses a shared deduper ledger with fresh integration and quota-selector instances and asserts that the second instance receives a reference context decision but submits again. This is an honest limitation, not a claim of restart-safe idempotency. Durable crash/restart provider idempotency remains a later separately gated requirement.

## Scope and evidence notes

- The manifest now inventories the implementation, three test files, five pinned dependency files, report, and three raw test outputs.
- The report retains the offline/Mock boundary: no production configuration, credentials, Cue path, deployment, or real provider/account use is claimed.
- The Stage 1 result, once accepted, would not itself authorize Stage 2, Cue injection, production wiring, deployment, real accounts, or production credentials.
- Test counts above are reported evidence from the delivery; no independent execution was performed for this review.

## Acceptance condition

Submit a new fixed-SHA revision that verifies dependency hashes before importing dependency modules, adds the pre-import execution-sentinel regression test, and updates the report, manifest, and raw test evidence for that revision. Then request a fresh review. Until then, Stage 1 Rev2 remains **REVISE / not accepted**.
