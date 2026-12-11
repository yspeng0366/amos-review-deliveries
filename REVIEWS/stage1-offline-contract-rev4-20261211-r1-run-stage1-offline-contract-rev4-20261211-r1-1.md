task_id: stage1-offline-contract-rev4-20261211
delivery_sha: 1e370c2ff42d2585e9a0736d7be63d6f3f5a7262
review_round: 1
run_id: run-stage1-offline-contract-rev4-20261211-r1-1
verdict: REVISE
next_action: Reject every un-attested preloaded orchestration package before treating Stage1 as safe, or establish verifiable pre-import attestation; add tests proving the chosen boundary.

# Review — Stage 1 Offline Contract Rev4

## Verdict

**REVISE — Stage 1 offline contract/integration is not accepted.** Review is pinned to delivery commit `1e370c2ff42d2585e9a0736d7be63d6f3f5a7262`; no moving-branch content was used as the review baseline.

## Blocking finding

### S1-R4-R1 — Preloaded-package check is still post-execution, not a trust boundary

Rev4 documents a preloaded-package policy in `_bootstrap_orchestration()`: when `orchestration` is already present in `sys.modules`, it derives the root from `loaded.__file__`, hashes the five dependency files on disk, checks loaded submodule paths, and then either accepts or raises `ImportError`.

The new regression test, `PreloadedPackageTests.test_preloaded_tampered_package_rejected`, explicitly appends a sentinel side effect to the candidate package's `__init__.py`, imports `orchestration`, asserts that the sentinel **already exists**, and only then imports `stage1_integration` and asserts rejection. This proves detection/rejection after the preloaded package's code has executed; it does not prevent that execution or its side effects.

That does not close the prior review's security boundary. A disk hash performed after import cannot establish which bytes were executed at import time. In particular, the current acceptance path still accepts a preloaded package when its files happen to match the pins at check time, without evidence that the package was verified before its `__init__.py` ran. The report's exclusion of post-import file replacement from the supported contract does not supply that missing provenance.

**Required correction:** make the trust rule explicit and enforceable. The safe default is to reject any preloaded `orchestration` package unless it carries a verifiable attestation created before package execution (and bind that attestation to the exact root and pinned file hashes). Do not infer pre-import trust from a post-import disk hash. Add isolated subprocess tests for both (a) an un-attested preloaded package whose initializer has a sentinel side effect and (b) the documented, positively attested path if one is supported. If no sound attestation mechanism is provided, reject all preloaded states and document that callers must import `stage1_integration` first so the cold-start verify-before-import path runs.

## Accepted improvements

- The cold-start path still resolves candidate roots and verifies the five pinned dependency files by hashing before importing `orchestration.*`; the earlier sentinel test for a mismatched cold-start dependency remains present.
- The Rev4 report now states the preloaded-package limitation honestly and the new test accurately acknowledges that the sentinel runs before the later rejection. This is useful disclosure, but it does not satisfy the trust boundary above.
- Restart semantics remain explicitly bounded: the SQLite context deduper is not a durable provider-submission/terminal ledger; a fresh integration/quota-selector instance may submit again after restart. The report does not claim crash/restart-safe provider idempotency.
- The report continues to constrain this work to Mock/offline integration, with no production configuration, credentials, Cue injection, or deployment.

## Evidence reviewed

- `parallel/STAGE1_OFFLINE_CONTRACT_REPORT.md` at the fixed delivery SHA (blob `bce2ce3d30088def311e198a22fc64e15a65c20c`).
- `evidence/stage1_targeted.txt` (blob `7e98c011c2b12f7442a01f33ec671ede76081327`): delivery-reported `103 passed, 28 subtests passed`, exit status 0.
- `evidence/stage1_combined.txt` (blob `f190f43f853065d1b333ebe05b7a2e7c129f453a`): delivery-reported `597 passed, 276 subtests passed`, exit status 0.
- `orchestration/stage1_integration.py` and `orchestration/test_stage1_rev2.py` at the same fixed SHA, including the bootstrap and preloaded-package regression test.
- `evidence/MANIFEST_STAGE1.sha256` at the same fixed SHA.

The report records an earlier combined run with one concurrency-flaky failure (`assert 15 == 16`) and a subsequent rerun with 597 passed / exit 0. The rerun is the supplied final evidence; the initial failure is retained in the report rather than hidden. These are delivery-provided outputs and manifest entries; **I did not independently rerun the test suites or independently recompute every manifest digest**.

## Scope decision

Stage 1 Rev4 is **not accepted** until S1-R4-R1 is closed. This verdict is limited to the reviewed offline/mock Stage 1 scope. It does not authorize Stage 2, Cue injection, production wiring/deployment, real accounts, or production credentials; those remain subject to their separate gates and explicit authorization.
