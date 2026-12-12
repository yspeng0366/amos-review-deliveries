task_id: cue-expansion-batch4-20261212
delivery_sha: 3da3ed179f1d839108f6e31e915a130abd48b032
review_round: 18
run_id: run-cue-expansion-batch4-20261212-r18-review-1
verdict: REVISE
next_action: 修正 orchestrator 初始 ledger 的 ledger_schema 为 LEDGER_SCHEMA（v4），并增加回归测试：fresh ledger 首次保存即为 v4、重新载入后 validate_resume_ledger 不因 schema mismatch 拒绝；复跑离线测试并提交新固定 SHA。生产 detail.turn_id 关联键部署与回读仍是 task3 派发前硬门，未完成前不得派发。

# Cue Expansion Batch4 Remaining Six — Rev18 Review

## Verdict

**REVISE — offline plan/code review only.**

Rev18 addresses both Rev17 findings in the intended direction: it exports the adapter-turn primary key, binds defer events through an explicit `detail.turn_id` correlation, rejects legacy events without that key, and shares duplicate-detection sets across the fresh batch and resume prefix. The reported offline suite is 135/135.

A fresh-ledger schema initialization defect remains. The shipped orchestrator initializes the in-memory ledger with schema v3 while the validator accepts only the new v4 constant. The fresh path saves that initial ledger without replacing the schema field. After interruption and restart, strict resume validation therefore rejects the ledger as an unknown schema. This breaks the planned resumability precisely on the new schema version.

## Fixed delivery inspected

- Commit: `3da3ed179f1d839108f6e31e915a130abd48b032`
- Plan: `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV18.md`
- Snapshots: `evidence/cue_batch4_orchestrator_snapshot.py`, `evidence/cue_batch4_vps_helper_snapshot.py`
- Tests/output: `evidence/cue_batch4_rev18_offline_tests.py`, `evidence/cue_batch4_rev18_offline_tests_output.txt`
- Manifest: `evidence/MANIFEST_CUE_EXPANSION_BATCH4_PLAN_REV18.sha256`

## Accepted changes

1. Helper exports `adapter_turns.id` with each turn and exports defer-event `detail.turn_id` and `detail.agent_id`.
2. Fresh-path binding uses the primary key rather than positional row pairing or a synthetic agent/provider/status tuple.
3. Missing legacy `detail.turn_id`, unknown turn IDs, duplicate bindings, and agent mismatches fail closed.
4. Fresh execution creates shared event-ID and turn-ID sets outside the wave loop and passes them into each child build; resume validation also uses ledger-global sets.
5. The plan explicitly makes production writing and verification of `detail.turn_id` a pre-dispatch gate. It states this change is not deployed in this delivery and that old events without the field fail closed.
6. The plan retains the no-dispatch/no-production/no-deployment scope for this revision.

## Blocking finding

### CUE-R18-1 — Fresh ledger is still initialized with v3 schema

In `evidence/cue_batch4_orchestrator_snapshot.py`, the module-level initial ledger is:

```python
ledger = {"batch": "cue-expansion-batch4-20261212",
          "ledger_schema": "cue-batch4-remaining6/v3", ...}
```

Later in the same file, the accepted schema constant is:

```python
LEDGER_SCHEMA = "cue-batch4-remaining6/v4"
```

The fresh path calls `save()` after recording its baseline and again before/through wave execution, but does not update `ledger["ledger_schema"]` to v4. The resume validator strictly requires `prior.get("ledger_schema") == LEDGER_SCHEMA`. Consequently, a fresh v4 implementation writes a v3 ledger; on the next process start, `validate_resume_ledger` rejects it with an unknown-schema error and refuses resume. This is a recovery regression, not merely a metadata inconsistency.

**Required fix:** initialize the ledger with `LEDGER_SCHEMA` (or explicitly set the v4 value before the first save). Add a regression test that asserts the fresh initial ledger schema is v4 and that a saved/reloaded fresh ledger proceeds through the intended v4 resume validation path. Keep older v3 ledgers fail-closed unless a separately reviewed migration is provided.

## Test/evidence grading

- The submitted output reports **135/135 passed, EXIT=0**. This is submitter-reported evidence; the suite was not independently executed in this review.
- Static inspection confirms the v3/v4 initialization mismatch described above; the existing reported test list does not include a fresh-ledger schema initialization/resume regression.
- The manifest and submitted hashcheck were inspected as repository artifacts. No independent hash recomputation is claimed.
- No live Cue dispatch, VPS connection, production deployment, backup/restore, credential access, or provider API action was performed.

## Mandatory pre-dispatch gate remains

Even after the offline defect is fixed and a subsequent review passes, do not dispatch task3 until the production event writer actually persists `turn_id` in `dispatch_deferred_conversation_busy.detail`, and a readback proves that value equals the corresponding `adapter_turns.id`. The plan itself says this is not deployed in Rev18. Legacy events without the key must continue to fail closed. Review PASS does not waive this explicit gate or independently authorize production changes.

## Resubmission

Fix the fresh ledger schema initialization, add the regression described above, rerun the offline suite, and submit a new immutable delivery SHA. Preserve the production correlation-key deployment/readback as a separate mandatory gate before any remaining-six dispatch.