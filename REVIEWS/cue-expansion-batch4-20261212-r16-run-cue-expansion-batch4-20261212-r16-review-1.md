task_id: cue-expansion-batch4-20261212
delivery_sha: 61d1ab08f2f83b11cd8744f75fa39199f7c27498
review_round: 16
run_id: run-cue-expansion-batch4-20261212-r16-review-1
verdict: REVISE
next_action: Resume 校验目前只检查 defer_events 字符串以 dispatch_deferred_conversation_busy 开头且数量相等；测试也用任意 fixture 字符串，未验证事件身份/结构/与 deferred turn 的逐项关联。请改为结构化且可校验的事件记录，逐项绑定 deferred turn（含稳定ID/必要字段并拒绝重复/伪造前缀），补 prefix-only、重复事件、delivered_turns=true 负测后重审。

# Cue Expansion Batch4 Remaining-6 Plan Rev16 — Review

## Verdict

**REVISE — offline plan/code review only.** Rev16 addresses the r15 turns-delta mismatch at the arithmetic level: the fresh path persists per-task delivered/deferred counts and defer event strings; resume requires a deferred count, an equally sized event list, exactly one delivered turn, and wave turns delta equal to two delivered turns plus deferred counts. The reported 108/108 offline cases cover the new count/delta mutations.

One evidence-integrity gap remains in the new resume contract. The persisted defer-event list is not validated as event records or bound item-by-item to the deferred-turn evidence. The validator accepts any string with the required prefix, and the supplied positive fixtures themselves use synthetic values such as `dispatch_deferred_conversation_busy|fixture`. Consequently, an arbitrary or duplicated prefix-only string can be counted as proof of a deferred turn and can justify an increased turns delta without proving that the corresponding defer event actually occurred.

## Fixed delivery inspected

- Commit: `61d1ab08f2f83b11cd8744f75fa39199f7c27498`
- Plan: `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV16.md`
- Implementation snapshot: `evidence/cue_batch4_orchestrator_snapshot.py`
- Tests/output: `evidence/cue_batch4_rev16_offline_tests.py`, `evidence/cue_batch4_rev16_offline_tests_output.txt`
- Manifest/hashcheck and dispatch-gate input/output were inspected.

## Accepted improvements

1. Fresh reconciliation now persists `delivered_turns`, `deferred_turns`, and `defer_events` on each task record.
2. Resume rejects missing/negative/bool deferred counts, absent/mismatched event-list length, wrong event prefix, and delivered counts other than one.
3. Per-wave resume validation binds `global_delta.turns` to `2 + sum(task.deferred_turns)` and independently checks the counts-before/after delta.
4. The self-consistent turns-delta-greater-than-two/no-matching-count case is covered, along with no-defer and matching-defer positive fixtures.
5. The submitted output reports 108/108 cases passing, EXIT=0. This is submitter-provided evidence; the test suite was not independently executed in this review.

## Blocking finding

### CUE-R16-1 — Deferred event evidence is only prefix/count checked, not bound to actual deferred turns

In `validate_resume_ledger()`, the new check is effectively:
- `deferred_turns` is a nonnegative integer;
- `defer_events` is a list of the same length;
- each item is a string whose value merely `startswith("dispatch_deferred_conversation_busy")`.

There is no validation of a stable event ID, canonical event structure, uniqueness, or an item-level relationship between a specific deferred-turn record and a specific defer event. The test fixture uses arbitrary strings ending in `|fixture`, demonstrating that the validator treats a prefix-shaped placeholder as sufficient evidence. Repeated copies of the same prefix-shaped value can also satisfy the count.

**Required:** persist structured defer-event records with stable identifiers and the fields needed to establish the event type and task/turn association; validate each record against the corresponding deferred-turn evidence and reject duplicate IDs/records. Add negative controls for a prefix-only fabricated value, duplicate event identity, and mismatched task/turn association. Also reject boolean `delivered_turns` explicitly (Python `True == 1` currently passes the `dl != 1` check), even though the fresh path writes an integer count.

## Evidence grading and limitations

- Static inspection was performed against the exact fixed delivery commit.
- The 108/108 test result, manifest, hashcheck, and gate output are submitter-provided evidence. No independent test rerun or SHA-256 recomputation is claimed.
- The dispatch-gate record is a submitted gate result, not authorization to dispatch. No Cue tasks were dispatched and no production action was performed.
- The stated user authorization remains limited by the established review-PASS-then-dispatch sequence; this REVISE does not open the dispatch gate.

## Required resubmission

Bind each deferred turn to a verifiable structured defer-event record, reject forged/duplicate/mismatched evidence and boolean delivered counts, add the negative controls above, rerun the offline suite, and submit a new fixed SHA.