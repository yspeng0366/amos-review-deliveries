task_id: cue-real-closed-loop-20261211
delivery_sha: aa174821d385e13ae2a2ecd80f08506f1d2a2e26
review_round: 1
run_id: run-cue-real-closed-loop-20261211-r1-1
verdict: REVISE
next_action: Bind provisional dispatch to the Cue agent only, supply reproducible baseline and raw L1-L3 evidence, and reconcile the four failing tests.

# Review

## Scope and fixed reference

Reviewed only the requested artifacts as present at delivery commit `aa174821d385e13ae2a2ecd80f08506f1d2a2e26`: the report, captured test output, and SHA-256 manifest, plus the implementation snapshot paths enumerated by that manifest. This verdict is not based on a moving branch.

## Blocking findings

1. **The provisional-dispatch gate is broader than the report describes.** In `impl-snapshot/app/coordinator.py`, `_agent_facts()` sets `provisional_dispatchable` for any non-blocked, non-manual agent in `configured` state with an unverified submit capability when the objective matches the Cue marker regex. `plan()` then permits that agent when explicitly required. `impl-snapshot/app/worker.py:is_provisional_marker_task()` repeats the same generic rule and does not require `agent_id == "cue"`. Thus the implementation is not Cue-specific: another configured, unverified machine agent can pass this special dispatch path with the same marker-shaped objective. This contradicts the report's description of a Cue-only provisional exception. Restrict the exception to the intended Cue identity (and the expected adapter/binding), and add negative tests proving another unverified agent cannot use it through either planning or worker recovery.

2. **The submitted regression run is red, and the “baseline already failed” explanation is unproven.** The exact captured output says `4 failed, 70 passed, 2 skipped, 339 deselected`, exit status 1. Failures include `test_coordinator_cue_end_to_end`, as well as automatic selection, Mock end-to-end planning, and coordinator re-entry. The report says the same four fail on an unpatched baseline, but the supplied test artifact contains only this failing run; it provides no baseline commit identity, baseline command, or baseline raw output. Preserve this run as red evidence and provide a reproducible baseline comparison plus a green post-change run, or explicitly classify and fix any newly introduced failures. Do not report this suite as passing.

3. **The claimed real L1-L3 production loop is not independently evidenced by the requested artifacts.** The report gives summarized assertions (credential accepted, credits reading, plan response, Manus task completion, message readback, registry revision) but the supplied test file is a pytest failure log, not raw binding/HTTP/provider/DB/registry readbacks. The two AMOS child IDs and common provider task are described, but the evidence needed to verify the claimed single provider-side task and the unknown/reconciliation sequence is not included. Attach redacted, timestamped source readbacks with stable references and hashes, without exposing the credential. Until then, L1-L3 remain report-asserted rather than independently substantiated by this delivery.

4. **The authorization statement is not auditable from this delivery.** The report says the key was injected “after user authorization” through a one-time form. No authorization record or scoped approval reference is included in the reviewed artifacts. This review cannot confirm or negate an out-of-band approval; the report's assertion alone is not an auditable authorization record. Keep any further credential injection, production mutation, or production wiring outside this review's approval scope unless separately authorized by the user through the required explicit process.

## Accepted observations

- The report correctly labels the overall result PARTIAL and says L4/L5 remain unverified; it does not claim full production readiness.
- The raw test output is preserved and clearly shows the four failures, two skips, and nonzero exit.
- The adapter snapshot uses conservative outcome handling in several relevant paths: submit transport ambiguity is represented as unknown, blind submit retry is avoided, and discovered artifacts are not represented as verified content.
- The manifest enumerates the report, test output, and six implementation/test snapshot files. This review did not independently recompute every listed SHA-256 digest or execute the suite.

## Required revision

- Make the provisional marker exception Cue-specific in both coordinator planning and worker recovery; add negative tests for another configured, unverified agent.
- Provide exact baseline commit/checkout identity, command, and raw baseline output to substantiate the “pre-existing failures” claim; retain the current red output and provide a green rerun after correction.
- Supply raw, redacted L1-L3 evidence and stable artifact hashes sufficient to audit binding, plan/dispatch, provider-side task identity, message readback, final registry state, and the unknown reconciliation.
- Include a reviewable reference for the claimed user authorization, or narrow the report to say authorization was asserted but not evidenced in this delivery.

## Scope boundary

REVISE applies to this Cue real-closed-loop delivery only. It does not authorize additional credential handling, production writes, deployment, Gateway production wiring, or any other production action. No secret value was requested, read, or reproduced during this review.
