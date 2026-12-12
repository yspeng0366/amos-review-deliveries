task_id: cue-expansion-batch4-20261212
delivery_sha: f13659875c6c38559e30665ae4b3b737d03e4e8a
review_round: 19
run_id: run-cue-expansion-batch4-20261212-r19-review-1
verdict: PASS
next_action: 离线计划/代码审查通过；task3 派发前仍必须部署生产 detail.turn_id 写入并回读证明其等于 adapter_turns.id。该生产门未完成前不得派发；本次 PASS 不授权生产变更或派发。

# Cue Expansion Batch4 Remaining Six — Rev19 Review

## Verdict

**PASS — offline plan/code review scope only.**

Rev19 closes the sole Rev18 blocker. The fresh in-memory ledger is now constructed with `ledger_schema: LEDGER_SCHEMA`, where the constant is `cue-batch4-remaining6/v4`. The fresh path saves that ledger without a later schema rewrite, and strict resume validation accepts only the current v4 schema. The regression coverage checks the initial value, first persisted save, a serialized/reloaded reconciled prefix through the resume validator, and continued rejection of legacy v3.

The previous Rev17/Rev18 identity-binding and ledger-global uniqueness protections remain present in the inspected snapshots. No new offline blocker was found.

## Fixed delivery inspected

- Delivery commit: `f13659875c6c38559e30665ae4b3b737d03e4e8a`
- Plan: `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV19.md`
- Code snapshots: `evidence/cue_batch4_orchestrator_snapshot.py`, `evidence/cue_batch4_vps_helper_snapshot.py`
- Tests/output: `evidence/cue_batch4_rev19_offline_tests.py`, `evidence/cue_batch4_rev19_offline_tests_output.txt`
- Manifest/hashcheck: `evidence/MANIFEST_CUE_EXPANSION_BATCH4_PLAN_REV19.sha256`, `evidence/cue_expansion_batch4_plan_rev19_hashcheck.txt`

## Findings and accepted changes

1. **CUE-R18-1 closed:** `BATCH_ID` and `LEDGER_SCHEMA` are defined before the initial ledger; the initial object references those constants and therefore starts at v4. The stale v3 literal is absent from the orchestrator snapshot.
2. **Fresh-save/resume regression added:** the test asserts the module's initial schema, invokes the actual `save()` for the fresh initial ledger and reads the persisted file, then exercises a JSON-serialized/reloaded reconciled prefix through `validate_resume_ledger`. The v3 negative control remains fail-closed.
3. **Prior correlation protections retained:** helper exports `adapter_turns.id` and event `detail.turn_id`; orchestrator binds by that primary key, rejects missing/unknown/mismatched bindings, and carries shared event-ID/turn-ID uniqueness sets through the fresh batch and resume validation.
4. **Production correlation gate remains explicit:** the plan states that the production event writer has not yet been deployed and requires writing `turn_id` into `dispatch_deferred_conversation_busy.detail`, deploying it, and reading back equality with `adapter_turns.id` before task3 dispatch.

## Test and evidence grading

- Submitted output reports **139/139 passed, EXIT=0**. This is submitter-reported evidence; the suite was not independently executed in this review.
- Static inspection confirms the schema initialization fix and the retained fail-closed resume check.
- The manifest and submitted hashcheck were inspected as repository artifacts. No independent SHA-256 recomputation is claimed.
- The fresh-save test persists the initial fresh ledger and uses a JSON round-trip for the populated resume fixture; it does not launch a separate orchestrator process. This is adequate for the narrow schema-initialization regression, but should not be represented as a full process-restart integration test.

## Mandatory pre-dispatch gate — NOT SATISFIED

Even after this offline review passes, **do not dispatch task3** until the production event writer persists `turn_id` in `dispatch_deferred_conversation_busy.detail` and a production readback proves that the value equals the corresponding `adapter_turns.id`. Rev19 explicitly says this deployment/readback has not occurred. Existing events without the correlation key must continue to fail closed.

This review did not connect to production, deploy code, perform a readback, create a backup, restore data, dispatch any of the remaining six tasks, or access credentials/provider APIs. Review PASS is not authorization for any of those actions.

## Resubmission

No further offline revision is required for the reviewed Rev19 scope. If the production correlation-key gate is completed, submit its deployment and readback evidence for a separate review before any remaining-six dispatch.
