task_id: cue-expansion-batch4-20261212
delivery_sha: 34576d2ddc4d6ed153d71edb9654f5cc17b7e6ad
review_round: 15
run_id: run-cue-expansion-batch4-20261212-r15-review-1
verdict: REVISE
next_action: 补齐 resume turns 锚点语义：每任务持久化 deferred_turns/defer events 并验证 wave turns 增量等于两条 delivered 加实际 deferred 总数；或明确禁止 defer 并在运行与恢复校验中统一要求 turns_delta=2。增加 turns_delta>2 的恢复账本负测，再送审。

# Cue Expansion Batch4 Remaining-6 Plan Rev15 — Review

## Verdict

**REVISE — offline plan/code review only.** Rev15 closes the two Rev14 findings in the provider reconciliation predicate and most resume-anchor relationships. Provider scans are now bound to the expected provider_ref and ticket, require task.detail HTTP 200 and the evidenced `stopped` status, complete pagination, unique event IDs, and exactly one user plus one assistant marker event with IDs and SHA-256 fields. The resume validator now checks global count deltas, baseline continuity, health/registry/container anchors, credit continuity and limits, and backup metadata.

One remaining semantic gap prevents acceptance: the resume validator permits any integer `turns` delta of 2 or greater, without binding the excess turns to persisted deferred-turn/event evidence. The live wave path currently calculates `deferred_total` from `rec["deferred_turns"]`, but never assigns that field to task records. Consequently a normally successful fresh wave can only pass with exactly two turns; a resume ledger claiming three or more turns can nevertheless pass the resume validator if its other anchors are adjusted consistently. The recovery gate is therefore weaker than the fresh-run reconciliation gate.

## Fixed delivery inspected

- Commit: `34576d2ddc4d6ed153d71edb9654f5cc17b7e6ad`
- Plan: `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV15.md`
- Code: `evidence/cue_batch4_orchestrator_snapshot.py`, `evidence/cue_batch4_vps_helper_snapshot.py`
- Tests/output: `evidence/cue_batch4_rev15_offline_tests.py`, `evidence/cue_batch4_rev15_offline_tests_output.txt`
- Manifest/hashcheck and dispatch-gate input/output were also inspected.

## Accepted improvements

1. `provider_scan_problems()` is now the actual predicate used by task reconciliation and resume validation. It checks exact provider_ref/ticket binding, task-detail HTTP/status, strict pagination completion, total/unique event counts, exact marker event types, nonempty unique event IDs, marker SHA-256 shape, and matching user/assistant counts.
2. The provider scanner obtains task.detail after message pagination and records the HTTP status and task status. Unaccepted statuses fail closed; the plan documents why only `stopped` is currently accepted.
3. Resume validation now binds each wave's `counts_before` to the preceding anchor, validates fixed global count deltas against both expected values and actual count differences, preserves alembic/health/ready/registry/container restart anchors, and checks credit continuity, HTTP status, per-wave and cumulative bounds.
4. Backup metadata now has path, mode, TOC, table-data-entry and timestamp checks.
5. The submitted offline suite reports 96/96 passing, EXIT=0, including provider-binding and anchor-mutation negative controls. This is accepted as submitter-provided evidence only; it was not independently rerun.

## Blocking finding

### CUE-R15-1 — Resume validator does not bind excess turn delta to deferred evidence

In `validate_resume_ledger()`, the `turns` delta is accepted when it is an integer, at least 2, and equals the difference between the two global count anchors. There is no upper bound and no relationship to per-task deferred-turn records.

In `run_waves()`, the wave check computes:

```python
deferred_total = sum(r.get("deferred_turns", 0) for r in recs)
if delta["turns"] != 2 + deferred_total:
    wave_problems.append(...)
```

But the inspected task-record path never writes `deferred_turns` into `rec`. Therefore `deferred_total` remains zero, and a fresh wave can be marked passed only when the global turns delta is exactly 2. The resume validator, however, accepts a semantically different ledger with `turns` delta 3 or higher, provided the global count anchor is adjusted to match.

This is a fail-open mismatch between fresh-run acceptance and restart acceptance. A malformed or altered ledger can claim a wave passed with unexplained extra turns, then be accepted for continuation.

**Required:** choose one consistent model:
- If deferred turns are permitted, persist each task's deferred turn count and corresponding defer-event evidence, then validate the per-task counts and require `wave.global_delta.turns == delivered_turns + sum(task.deferred_turns)`; or
- If deferred turns are not permitted for this batch, require `turns_delta == 2` in both fresh-run and resume validation, and remove the unused deferred allowance.

Add a resume negative test with a self-consistent `turns_delta > 2` and no matching deferred evidence. The test must exercise `validate_resume_ledger()`, not only a helper predicate.

## Evidence grading and limitations

- Static inspection was performed against the exact fixed delivery commit.
- The 96/96 test output, manifest, hashcheck, and gate output are submitter-provided artifacts. No independent test rerun or SHA-256 recomputation is claimed.
- No production database, VPS, provider API, backup, restore, credential, or live Cue dispatch was accessed or operated during this review.
- No task3–task8 dispatch was performed. This review does not itself authorize dispatch.

## Required resubmission

Close CUE-R15-1 with matching fresh-run and resume semantics, add the stated negative test, preserve the no-dispatch-before-accepted-review boundary, and submit a new fixed SHA.
