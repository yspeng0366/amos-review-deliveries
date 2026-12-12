task_id: cue-expansion-batch4-20261212
delivery_sha: f4df4aff7d721f9460b51e8f67483be81618f8b0
review_round: 17
run_id: run-cue-expansion-batch4-20261212-r17-review-1
verdict: REVISE
next_action: 为每条 deferred adapter_turn 提供数据库稳定主键/唯一 turn identity，并从同一来源直接绑定对应 task_event（或明确、可验证的关联键）；fresh 路径跨任务共享 event_id/turn identity 去重集合。补多次 deferred、同 agent/provider_ref 多 turn、跨任务重复 event_id 的 fresh-path 集成负测后重审。

# Cue Expansion Batch4 Remaining-6 Plan Rev17 — Review

## Verdict

**REVISE — offline plan/code review only.** Rev17 materially improves the r16 evidence shape: defer events are structured, task/ticket/child/provider associations are checked, prefix-only strings and malformed records are rejected, boolean delivered counts are rejected, and the resume validator maintains ledger-wide duplicate sets. The submitted suite reports 125/125 passing.

One core evidence-binding gap remains: the claimed per-turn binding is still synthesized from non-unique adapter-turn fields and positional pairing, rather than a stable adapter-turn identity or a verifiable database relationship between the adapter turn and its defer event. The fresh execution path also resets duplicate-detection sets for every child, so the ledger-wide uniqueness guarantee is not enforced while building a fresh batch.

## Fixed delivery inspected

- Commit: `f4df4aff7d721f9460b51e8f67483be81618f8b0`
- Plan: `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV17.md`
- Implementation: `evidence/cue_batch4_orchestrator_snapshot.py`, `evidence/cue_batch4_vps_helper_snapshot.py`
- Tests/output: `evidence/cue_batch4_rev17_offline_tests.py`, `evidence/cue_batch4_rev17_offline_tests_output.txt`
- Manifest/hashcheck and dispatch-gate input/output inspected.

## Accepted improvements

1. Structured defer-event records now require the exact key set and validate event type, task index, ticket, child, provider_ref, turn_ref shape, and parseable timestamp.
2. Resume validation rejects duplicate event IDs and duplicate turn refs across the persisted ledger.
3. `delivered_turns` now explicitly rejects booleans.
4. Negative tests cover prefix-only strings, duplicate IDs, mismatched associations, malformed fields, invalid turn refs, invalid timestamps, and the boolean count.
5. Submitted output reports 125/125 passing, EXIT=0. This is submitter-provided evidence; tests were not independently executed in this review.

## Blocking findings

### CUE-R17-1 — turn_ref is not a stable adapter-turn identity; event pairing is positional

The helper's `task_detail()` exports adapter turns using only `agent_id|provider_ref|delivery_status`:

`SELECT agent_id, coalesce(provider_ref,''), delivery_status FROM adapter_turns WHERE amos_task_id=...`

It does not export the adapter_turns primary key (or another unique per-turn identifier), nor a database association key linking a particular adapter turn to a particular `task_events` row. The defer event query separately exports `id|event_type|created_at`. The orchestrator then zips the deferred-turn list with the event-row list in their respective order and writes the synthetic `turn_ref` from the three non-unique adapter-turn fields.

This is not an item-level identity binding. Two deferred adapter turns for the same agent/provider_ref/status produce the same turn_ref; the current resume validator will reject them as duplicates, while the fresh builder cannot distinguish which event belongs to which turn. More importantly, matching counts and order do not prove that a particular event corresponds to a particular adapter turn.

**Required:** export a stable adapter_turns primary key/unique identity and bind each defer event to that identity using an actual schema relationship or a documented, independently verifiable correlation field. Do not use list order or the agent/provider/status tuple as the identity. Add tests for multiple deferred turns on the same child/provider, and for event/turn ordering changes.

### CUE-R17-2 — fresh path does not enforce ledger-global uniqueness

`build_defer_event_records()` calls `defer_event_problems(..., set(), set())` for every child. Consequently, event_id and turn_ref duplicate detection is local to one child during fresh execution. The resume path does use shared `seen_event_ids` and `seen_turn_refs`, but that only catches collisions if a ledger is later resumed; it does not make the initial fresh batch fail closed before advancing waves.

**Required:** create shared event-ID and turn-identity sets for the entire fresh batch/ledger and pass them through every child reconciliation. Add a fresh-path negative test where two children return the same event ID (and, separately, the same turn identity); assert the wave fails and later waves are not run.

## Evidence grading and limits

- Static inspection was performed against the exact fixed delivery commit.
- The 125/125 output, manifest/hashcheck, and dispatch-gate evidence are submitter-provided. No independent test execution or SHA-256 recomputation is claimed.
- The gate output is not dispatch authorization. The plan itself says this round did not dispatch tasks, contact production, or perform backup/restore.
- No Cue task was dispatched and no production action was performed in this review.

## Required resubmission

Use a stable adapter-turn identity and a verifiable event-to-turn association; enforce duplicate detection across the whole fresh batch, not just during resume. Add the integration negative controls above, rerun the offline suite, and submit a new fixed SHA.