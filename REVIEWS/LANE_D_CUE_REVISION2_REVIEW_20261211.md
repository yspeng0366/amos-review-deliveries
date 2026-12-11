# Lane D Cue Revision 2 Review — REVISE

- Review date: 2026-12-11
- Fixed delivery commit: `aea0adc8644a28582ca549f93069ddc12873c6cd`
- Reviewed: `parallel/lane-d-cue.md` Revision 2 and the exact script/test snapshot in the same commit
- Verdict: **REVISE**
- Scope: non-production script and adapter preparation review. No key injection, real Manus call, or production change was performed.

## Summary

Revision 2 makes substantial progress against Revision 1:
- provisional registration now writes `submit.verified=false`;
- it adds script-level fault-injection tests (28 passed, as reported) and reruns the adapter suite (50 passed);
- the injection script supports isolated temporary paths and tests several rollback, secret-handling, and filesystem cases;
- the delivery remains explicit that Cue is unverified and no production key was injected.

However, the central registry transition is still not safe under ambiguous HTTP outcomes. The tests inject failures that occur before the fake Hub mutates state; they do not model a server that commits a mutation and then loses the response. The injection wrapper also collapses verifier exit codes 4/5 into exit 3, obscuring the critical waiting/outcome-unknown distinction. These are acceptance blockers.

## Findings

### D1 — Registry promotion is not safe under apply-then-response-loss (blocking)

In `lane-d/amos-cue-verify.py:set_registry()`, promotion performs:
1. `POST /agents/cue/status` to set `healthy`;
2. `PUT /agents/cue/capabilities` to set `submit.verified=true`.

If the first request is applied by Hub but its response is lost or returns an ambiguous server error, `post_status()` raises before entering the compensation `try` block. The registry can remain `status=healthy, submit.verified=false`.

If the second request is applied but its response is lost, the `except` block compensates only by restoring the prior status. It does not first re-read the capability flag or force `submit.verified=false`. The actual registry can therefore end up with `status=configured/unverified, submit.verified=true` while the client believes promotion failed.

The current fake-Hub tests do not expose either case: the injected `"uncertain"` action raises before the fake endpoint mutates state. The tests therefore prove only pre-apply failures, not ambiguous commit outcomes.

Required:
- Add apply-then-raise/response-loss fault injection for both promotion requests and downgrade requests.
- After any ambiguous mutation result, re-read the registry and reconcile from observed server state; do not infer whether a mutation happened from the transport result.
- Ensure every externally observable intermediate/final state obeys a clearly defined consumer invariant. With separate endpoints, a strict atomic two-field transition cannot be guaranteed by request ordering alone; either consumers must gate solely on the verified capability flag and status semantics must explicitly permit a transition, or Hub must provide an atomic transition endpoint/conditional versioned update.
- Add assertions for all intermediate snapshots and the final re-read after each injected ambiguous outcome.

### D2 — Injection wrapper destroys verifier exit-code semantics (blocking)

The verifier documents:
- 3 = definitive failure;
- 4 = waiting/timeout/locked;
- 5 = outcome_unknown.

But `amos-cue-inject.sh` handles the nonzero 4/5 branch with `fail "..."`, and `fail()` always exits 3. The script tests currently encode this behavior by asserting return code 3 for verifier exit 4 and 5.

Although the wrapper says it keeps the key/config for recovery, the caller receives the same exit code as a definitive failure. This collapses the most important distinction in the state machine and makes automated orchestration or operator handling unsafe.

Required:
- Preserve the verifier's 4 and 5 exit codes through the wrapper (while printing the recovery instructions and retaining configuration).
- Add wrapper tests asserting exact propagated exit codes 4 and 5, plus exit 3 only for definitive failure/rollback.
- Ensure rollback failure has its own unmistakable result and is not confused with a normal definitive failure.

### D3 — Registry transition test matrix is incomplete (blocking evidence gap)

The new tests are valuable but the report overstates coverage of “each request” failure:
- promotion status POST failure is tested only as a pre-apply exception;
- promotion capability PUT failure is tested only as a pre-apply HTTP 500;
- provisional PUT/POST paths do not test apply-then-response-loss;
- there is no concurrency/observer test proving that another Hub consumer cannot observe a misleading healthy/verified combination during the two-request window.

Required: extend the fake Hub to record mutation-then-response-loss and observer snapshots, then rerun the focused suite and include the raw output.

## Additional observations

- The script injection tests are isolated with temporary paths and stubbed commands; this is a meaningful improvement over Revision 1.
- The key test checks that the test key is absent from captured output, the verifier stub's argv/environment dump, and the verification log. It does not exercise real VPS privileges, Docker, Hub, or Manus, and must not be described as production proof.
- The manifest and fixed delivery include both scripts and test sources, improving reviewability. Adapter evidence remains mock-transport-only and does not establish a real Manus connection.
- The injection wrapper's `fail()` helper always exits 3. This is acceptable for ordinary preflight rejection but not for forwarding verifier state-machine outcomes 4/5.
- No real key was injected, no real Manus request was made, and no production system was changed. Keep Cue `unverified`, L1 FAILED, L2–L5 UNVERIFIED.

## Required Revision 3 actions

1. Close D1 with apply-then-response-loss tests and robust server-state reconciliation (or an atomic/versioned Hub operation).
2. Close D2 by preserving exact verifier exit codes 4/5 through the injection wrapper.
3. Expand the transition tests to cover ambiguous outcomes and observer-visible states, not only pre-apply failures.
4. Re-run and package exact script tests, raw outputs, and updated manifest hashes.
5. Keep production injection, real Manus verification, and any deployment separate; this review does not grant authorization for those actions.

## Verdict and boundary

**REVISE.** Revision 2 resolves important parts of the prior review, but the registry transition remains unsafe under ambiguous network outcomes and the wrapper erases the verifier's waiting/unknown exit semantics. No production key injection, real Manus task, or production change is authorized by this review.
