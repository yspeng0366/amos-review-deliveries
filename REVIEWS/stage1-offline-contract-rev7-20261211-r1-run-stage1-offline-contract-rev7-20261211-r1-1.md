task_id: stage1-offline-contract-rev7-20261211
delivery_sha: 083ff11ba2d020392b2ce052a9903308627e8d1b
review_round: 1
run_id: run-stage1-offline-contract-rev7-20261211-r1-1
verdict: PASS
next_action: Stage 1 Mock/offline contract accepted; retain the documented restart-idempotency and non-production boundaries before any separately authorized next stage.

# Stage 1 Offline Contract Rev7 — Review 1

## Verdict

**PASS — Stage 1 Mock/offline contract scope only.**

Reviewed exactly as committed at `083ff11ba2d020392b2ce052a9903308627e8d1b`. Both Rev6 blocking findings are closed by the delivered source, regression tests, and raw evidence.

## Rev6 finding closure

### S1-R6-R1 — conftest import-cache bypass: CLOSED

At this fixed SHA, root `conftest.py` no longer uses ordinary `import stage1_integration` as its bootstrap. It creates a file-based import spec for `orchestration/stage1_integration.py` under the dedicated module name `amos_stage1_bootstrap`, inserts that module into `sys.modules` before execution, executes it, and only then aliases the verified module as `stage1_integration`.

This bypasses a pre-planted `sys.modules["stage1_integration"]` entry. The loaded module's bootstrap performs dependency pin verification before importing `orchestration`; a preloaded `orchestration` package is rejected by the integration bootstrap. The fixed-SHA test additions cover:
- a subprocess with a fake preloaded `stage1_integration`, followed by execution of the actual repository root conftest and confirmation that the real Stage1 API is available;
- a subprocess that preloads `orchestration` and then executes the actual root conftest, asserting fail-closed rejection.

The previous Rev5/Rev6 forged-marker issue remains closed: the integration bootstrap does not accept a process-local attestation marker as proof.

### S1-R6-R2 — red combined evidence/report mismatch: CLOSED

The Rev6 failed run is preserved as `evidence/stage1_combined_rev6_red.txt`, including the original watcher migration failure and exit status 1. Rev7's report explicitly identifies that prior run as red and corrects the earlier unsupported Rev6 green claim.

The new `evidence/stage1_combined.txt` records:
- command: `python -m pytest orchestration/ channel/ watcher/ -q`
- Python 3.12.3
- **601 passed, 276 subtests passed**
- **exit_status=0**

The new targeted output records:
- command: `python -m pytest orchestration/test_stage1_integration.py orchestration/test_stage1_persistence.py orchestration/test_stage1_rev2.py -q`
- Python 3.12.3 / pytest 9.2.0
- **107 passed, 28 subtests passed**
- **exit_status=0**

The report's Rev7 section also records orchestration-only results of 319 passed / 145 subtests. The supplied raw targeted and combined outputs agree with the corresponding Rev7 claims.

## Fixed-SHA artifact and manifest review

- `parallel/STAGE1_OFFLINE_CONTRACT_REPORT.md` was read at the requested SHA; Rev7 records both finding closures and the corrected historical red-run treatment.
- `evidence/stage1_targeted.txt` was read at the requested SHA; its captured result is 107 passed / 28 subtests / exit 0.
- `evidence/stage1_combined.txt` was read at the requested SHA; its captured result is 601 passed / 276 subtests / exit 0.
- `evidence/stage1_combined_rev6_red.txt` preserves the prior 598 passed / 1 failed / 276 subtests / exit 1 result.
- `evidence/MANIFEST_STAGE1.sha256` includes the Rev7 conftest, test, report, and evidence entries. The changed conftest and test file hashes correspond to the files present at this delivery SHA.

Test results are delivery-reported evidence. This review did not independently rerun the suites or independently recompute every manifest entry from a checkout; the verdict relies on fixed-SHA source inspection and the supplied captured outputs.

## Accepted scope and limitations

The Stage 1 composition remains Mock/offline: deterministic fake adapter, no network calls, no real provider/account credentials, and no production deployment. The report continues to disclose that provider submission idempotency is not restart-durable: a fresh integration/quota-selector instance can resubmit after restart even when the shared context ledger yields a reference decision. That limitation is explicitly tested and is not represented as solved by this PASS.

This PASS accepts the Stage 1 offline contract and its supplied evidence only. It does **not** authorize Stage 2 execution, Cue injection, production wiring, deployment, Manus Key injection, real accounts, production credentials, or production readiness. Those remain separately gated and require explicit user authorization and a separate taskbook.

