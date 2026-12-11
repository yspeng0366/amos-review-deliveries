task_id: cue-unknown-recovery-fix-20261211
delivery_sha: 85cf4c2042a1e5c0e3501256c3e7dadea7521b74
review_round: 1
run_id: run-cue-unknown-recovery-fix-20261211-r1-1
verdict: REVISE
next_action: Restore the Cue-only guard in is_provisional_marker_task (or provide a separately authorized, explicitly scoped design for other agents), add a regression test proving non-Cue agents cannot use the Cue verification marker, then resubmit a fixed-SHA evidence bundle.

# Review — Cue unknown recovery fix R1

## Verdict

**REVISE.** The core unknown-recovery changes are directionally sound and the submitted test evidence is unusually transparent, but the implementation snapshot contains an unrelated authorization-gate broadening: the existing Cue-only provisional-marker restriction has been removed. This changes which agents may be driven under the provisional verification exception and is not justified by the task's stated Cue recovery scope.

## Fixed-SHA scope

Reviewed exactly delivery commit `85cf4c2042a1e5c0e3501256c3e7dadea7521b74` and the four requested artifacts:

- `parallel/CUE_UNKNOWN_RECOVERY_FIX_REPORT.md`
- `evidence/MANIFEST_CUE_UNKNOWN_RECOVERY.sha256`
- `evidence/cue_unknown_recovery_hashcheck.txt`
- `evidence/cue_unknown_recovery_log_binding.txt`

Also inspected the same-SHA supporting test output and implementation snapshots:
`evidence/cue_unknown_recovery_tests.txt`,
`impl-snapshot/app/adapters/manus_cue.py`,
`impl-snapshot/app/worker.py`,
`impl-snapshot/tests/test_cue_unknown_recovery.py`, and
`impl-snapshot/tests/test_r1_regressions.py`.

## Findings

### 1. Blocking issue: provisional marker gate broadened beyond Cue

In `impl-snapshot/app/worker.py`, `is_provisional_marker_task` previously required `task.agent_id == "cue"` before accepting the exact `[AMOS-CUE-VERIFY-…]` objective. The submitted implementation changes that condition to only require a non-empty `task.agent_id`:

```python
if not task.agent_id or not _PROVISIONAL_MARKER_RE.fullmatch(task.objective or ""):
    return False
```

This means any configured, non-manual-handoff agent with an unverified submit capability can now qualify for the Cue-specific provisional marker path. The marker regex remains Cue-specific, but the agent identity restriction no longer does. That is an unrelated expansion of the worker's provisional verification eligibility and is not needed to fix Cue's unknown recovery.

Restore the Cue identity guard. If support for provisional markers across other agents is intended, it needs a separate explicit scope decision and its own per-agent marker/authorization design. Add a regression test demonstrating that a non-Cue agent with the Cue marker objective is rejected, while the intended Cue case remains accepted.

### 2. Core recovery logic

The remaining reported changes address the two stated failure modes coherently:

- The adapter classifies a stopped provider response as `running/turn_pending` only when the current submitted-turn window is non-empty and contains only `user_message` events. Idle stops, empty windows, agent activity, and missing turn context retain conservative handling; no success is inferred from this shortcut.
- The worker no longer treats every `unknown` as a safe acknowledgement. An unknown task with a persisted `provider_ref` continues read-only poll/collect and is rescheduled; an unknown task with a proven absent provider reference is safe-acked to avoid an endless queue loop.
- The report and tests state that dispatch idempotency prevents resubmission during recovery. The new tests cover stale-stop classification, idle-stop conservatism, provider-ref rescheduling, no-ref safe acknowledgement, and no resubmit.

These are acceptable in principle, subject to fixing the unrelated provisional-marker gate expansion and rerunning the relevant suite.

### 3. Test evidence and baseline disclosure

The delivery reports the focused related suite as **59 passed, EXIT=0** and shows four of the five new tests failing on the parent implementation, supporting that the tests exercise changed behavior. The full suite is reported as **387 passed, 22 skipped, 11 failed, EXIT=1**; the same 11 failures are reported on parent commit `b6ab0bf720b84c61428b1d246c3b38f44ae141df`, with a prior run's additional flaky failure passing on rerun. The report does not misrepresent the full suite as green. These are delivery-supplied results; this review did not independently rerun them.

The manifest lists six payloads and the supplied hashcheck records all six as OK with EXIT=0. The log-binding file binds the report, tests, and source snapshots to implementation commit `faeb1571a71e0ca803a7bafcff4f91231e15ac6e`, parent `b6ab0bf720b84c61428b1d246c3b38f44ae141df`, and the manifest digest. These integrity checks are accepted as delivery-supplied evidence, not independently rerun host-side checks.

## Boundary and disposition

The report explicitly says the candidate is non-production, not deployed, no real task was dispatched, no other agent was touched, and no secrets were read. It also says implementation-repository push was not performed. No production deployment, production write, real task dispatch, or other-agent expansion is accepted by this review.

**Disposition:** retain the useful Cue unknown-recovery changes, restore the Cue-only provisional-marker eligibility boundary, add the negative cross-agent regression test, and rerun the focused suite plus relevant regressions. Resubmit the corrected implementation snapshot and evidence under a new fixed SHA. This verdict does not authorize deployment or expansion-batch dispatch.
