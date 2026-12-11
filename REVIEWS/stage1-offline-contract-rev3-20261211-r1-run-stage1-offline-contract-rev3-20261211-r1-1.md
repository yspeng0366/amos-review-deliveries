task_id: stage1-offline-contract-rev3-20261211
delivery_sha: 3ae87746cf081448ea228177b209cfadc0f4f2f5
review_round: 1
run_id: run-stage1-offline-contract-rev3-20261211-r1-1
verdict: REVISE
next_action: Define and enforce a safe policy for preloaded orchestration modules, with a regression test proving mismatched preloaded package code cannot be treated as safely verified.

# Stage 1 Offline Contract Rev3 — Review

## Verdict

**REVISE — Stage 1 offline contract/integration is not yet accepted.** This review is against immutable delivery commit `3ae87746cf081448ea228177b209cfadc0f4f2f5`.

Rev3 fixes the normal cold-start ordering defect from Rev2: candidate dependency files are hashed before the normal `orchestration.*` imports, and the verified candidate root is inserted at the front of `sys.path`. The new isolated subprocess sentinel test demonstrates that a tampered `bounded.py` selected through `AMOS_ORCHESTRATION_PARENT` is rejected before its module-level sentinel executes.

One edge case remains in the bootstrap path.

## Blocking finding

### S1-R3-R1 — Preloaded orchestration package is verified only after its code has already executed

In `_bootstrap_orchestration()`, when `sys.modules.get("orchestration")` is non-None, the code obtains the already-loaded package's root and calls `verify_dependency_pins(root)`. This verifies the files on disk, but it cannot establish that the package's code was safe when it was imported: Python has already executed `orchestration/__init__.py` before `stage1_integration` reaches this branch. If the caller previously imported a mismatched or modified package, any module-level side effects have already happened before the pin check raises.

The current regression test does not exercise this branch. `PinBeforeImportTests.test_mismatched_dependency_never_imported` starts a clean subprocess, sets `AMOS_ORCHESTRATION_PARENT` to the tampered root, and tests the cold-start candidate path. It does not preload a mismatched `orchestration` package before importing `stage1_integration`.

**Required correction:** choose and enforce an explicit safe policy for preloaded packages. A defensible fail-closed policy is to reject a pre-existing `orchestration` entry in `sys.modules` unless its import provenance can be established as having been verified before execution; merely hashing its files after import is insufficient. Add an isolated subprocess regression test that preloads a deliberately tampered package whose `__init__.py` has a module-level sentinel, then attempts to import `stage1_integration`. The test must demonstrate that the implementation does not claim this path is safe after the sentinel has already run; preferably make the supported API reject such preloaded/unverifiable state and document the constraint. Keep the ordinary cold-start sentinel test as well.

This finding is limited to the preloaded-package branch. The normal cold-start branch is materially improved and its new sentinel test is relevant evidence.

## Prior findings reassessed

### Rev2 S1-R1 / import-time dependency pinning

**Partially closed.** The dependency repository, commit `7516162b8c097b0b5239955ec8e1eb3aaf93d4e8`, and five source SHA-256 pins remain explicit. For a clean process, the bootstrap locates candidate roots by file existence, hashes the pinned files without importing them, and inserts the verified root at the front of `sys.path` before importing dependency modules. The cold-start tamper/sentinel test covers this route. The preloaded-package branch described above prevents full acceptance.

### Rev2 S1-R2 / raw test outputs

**Closed at the evidence-inventory level.** The fixed delivery includes:
- `evidence/stage1_targeted.txt`: exact pytest command, Python 3.12.3, pytest 9.2.0, 102 passed / 28 subtests, exit status 0.
- `evidence/stage1_tests.txt`: exact pytest command, Python 3.12.3, 314 passed / 145 subtests, exit status 0.
- `evidence/stage1_combined.txt`: exact pytest command, Python 3.12.3, 596 passed / 276 subtests, exit status 0.

All three output files are listed in `evidence/MANIFEST_STAGE1.sha256`. The report's Revision 3 section matches these outputs. Its earlier baseline/test-summary sections still contain the historical Rev1 counts (97/309/591); the revision-specific section correctly records the updated Rev3 counts, but consolidating the summary would improve clarity. These are delivery-provided outputs; **I did not independently rerun the tests**.

### Rev2 S1-R3 / restart boundary

**Closed.** The report continues to state clearly that provider-submission idempotency is not restart-durable. The SQLite deduper protects context delivery, not durable provider submission/terminal state; a fresh integration and quota-selector instance can submit again after restart. The focused test explicitly pins this limitation. This is an honest Stage 1 boundary, not a claim of restart-safe behavior.

## Scope

The report retains the Mock/offline boundary and does not claim production wiring, deployment, credentials, real provider/account access, or Cue injection. A Stage 1 acceptance would not authorize Stage 2 or any of those excluded activities.

## Acceptance condition

Submit a new fixed-SHA revision that makes the preloaded-package policy genuinely fail closed (or explicitly narrows the supported import contract without claiming protection for already-executed code), adds the preloaded-package regression test, and updates the report, manifest, and raw test evidence. Then request a fresh review. Until then, Stage 1 Rev3 remains **REVISE / not accepted**.
