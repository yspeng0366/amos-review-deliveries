task_id: stage1-offline-contract-rev5-20261211
delivery_sha: f9aea86e08165f80d6e5f7929785d11238ef72ed
review_round: 1
run_id: run-stage1-offline-contract-rev5-20261211-r1-1
verdict: REVISE
next_action: Make the pre-import attestation unforgeable within the documented process threat model, and add a subprocess regression test that preloads a forged attestation alongside a malicious orchestration package.

# Review — Stage 1 Offline Contract Rev5

## Verdict

**REVISE — Stage 1 offline contract/integration is not yet accepted.** This review is pinned to delivery commit `f9aea86e08165f80d6e5f7929785d11238ef72ed`.

## Blocking finding

### S1-R5-R1 — The pre-import attestation is a forgeable `sys.modules` marker

Rev5 correctly changes the intended policy: an `orchestration` package already in `sys.modules` is rejected unless a pre-import attestation is present; `stage1_attestation.attest(root)` hashes the five pinned dependency files before importing `orchestration`; and the accepted preload must have the attested root.

However, the proof is represented solely by a mutable, publicly named `sys.modules['amos_stage1_attestation']` module with ordinary attributes `root`, `commit`, and `sha256`. The consumer in `_bootstrap_orchestration()` checks only those attributes. It does not establish that this object was created by the trusted `attest()` implementation or that the function actually ran.

Any code that executes earlier in the process can install a plain module/object under that key with the expected values, then preload a malicious `orchestration` package from the claimed root. The later Stage1 check accepts the forged marker if the package path and fields match. The same namespace-shadowing issue can affect `conftest.py`'s `from stage1_attestation import attest`: a pre-populated `sys.modules['stage1_attestation']` entry takes precedence over the repository path inserted into `sys.path`.

This is not a hypothetical post-import disk mutation. It is a direct bypass of the new pre-import proof mechanism: the evidence object is forgeable through the exact global registry used as its authority.

**Required correction:** make the attestation provenance non-forgeable under the stated threat model. For example, use a trusted bootstrap that cannot be shadowed by pre-existing module entries and pass an opaque capability/object through a controlled import boundary, with the trusted verifier itself anchored to an independently trusted entry point. Do not treat matching public attributes in `sys.modules` as proof. Add an isolated subprocess test that preloads a forged `amos_stage1_attestation` marker (and, separately if applicable, a forged `stage1_attestation` module), then preloads a malicious package with a sentinel; Stage1 must reject before accepting the package. Document the boundary if arbitrary code execution before the trusted bootstrap is explicitly outside scope, but the current implementation must not claim the marker itself is a verifiable attestation.

## Improvements accepted

- The cold-start path retains verify-before-import behavior.
- Un-attested preloaded packages are rejected even when the on-disk dependency pins match.
- The new positive-path test exercises a preload after calling `stage1_attestation.attest(root)`; this demonstrates the intended call sequence, although it does not test resistance to a forged marker.
- Root matching and loaded-submodule path checks are retained.
- Restart behavior remains honestly scoped: the context deduper is not a durable provider-submission ledger, and fresh instances can submit again after restart.
- The report continues to state Mock/offline scope and does not claim production readiness, Cue authorization, credentials, or deployment.

## Evidence reviewed

- `parallel/STAGE1_OFFLINE_CONTRACT_REPORT.md` at the fixed delivery SHA (blob `ae411f3840f80c785bf4814c156dfb5f6f3a512a`).
- `evidence/stage1_targeted.txt` (blob `a80b00ffe079f7b17fdf543a38174ffcca75da8d`): delivery-reported `105 passed, 28 subtests passed`, exit status 0.
- `evidence/stage1_tests.txt` (blob `d1fe301b5d469d67c5b5e1bb1420bb13ef36cdd0`): delivery-reported `317 passed, 145 subtests passed`, exit status 0.
- `evidence/stage1_combined.txt` (blob `a05f57b2ecb79308c9fa56cf1e27536fd95cec8b`): delivery-reported `599 passed, 276 subtests passed`, exit status 0.
- `stage1_attestation.py`, `conftest.py`, `orchestration/stage1_integration.py`, `orchestration/test_stage1_rev2.py`, and `evidence/MANIFEST_STAGE1.sha256` at the same fixed SHA.

The three supplied output files agree with the Revision 5 counts and include commands, Python/pytest versions, and exit status. These are delivery-provided results; **I did not independently rerun the test suites or independently recompute every manifest digest**.

## Scope decision

Stage 1 Rev5 is **not accepted** until S1-R5-R1 is closed. This verdict applies only to the reviewed offline/mock Stage 1 scope. It does not authorize Stage 2, Cue injection, production wiring/deployment, real accounts, or production credentials; those remain subject to separate gates and explicit authorization.
