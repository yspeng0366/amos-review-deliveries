task_id: cue-expansion-batch4-20261212
delivery_sha: 9d92cd3b163789448a23b96fa2b04c850c85be32
review_round: 9
run_id: run-cue-expansion-batch4-20261212-r9-1
verdict: REVISE
next_action: 提供当前对话中可核验的用户明确授权，并补齐六项任务的完整 objective、task/ticket 映射及逐项派发约束后重新送审；授权前保持停止派发。

# Cue Expansion Batch4 Remaining-6 Plan Rev9 Review

## Verdict

**REVISE.** This review applies only to the three artifacts at fixed delivery SHA `9d92cd3b163789448a23b96fa2b04c850c85be32`. Rev9 improves the plan structure, but does not establish authorization or make the six planned dispatch payloads independently reviewable. The remaining-six dispatch stop remains in force.

## Fixed-SHA artifacts reviewed

- `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV9.md`
- `evidence/MANIFEST_CUE_EXPANSION_BATCH4_PLAN_REV9.sha256`
- `evidence/cue_expansion_batch4_plan_rev9_hashcheck.txt`

## Findings

### Blocking

1. **Authorization is asserted by the artifact, not evidenced in the current user conversation.** Rev9 states that the user explicitly authorized the remaining six tasks at 2026-12-12 02:39 CST, relayed from a “main chat option confirmation.” That underlying user confirmation is not present in the review conversation/history available for this review. The artifact's assertion cannot authorize itself. Prior review state explicitly kept these six dispatches stopped pending separate explicit user authorization. Do not dispatch based on this document alone.
2. **The six dispatch objectives are not included.** The plan lists short task labels for tasks 3–8, then says the full objectives are sourced from `orchestrator TASKS[2:8]` and will be copied at dispatch time. That source is not among the submitted artifacts. Consequently, this review cannot verify the exact objective text, the task identity/order, or that the delivered prompt is restricted to the stated read-only/text-only scope.
3. **There is no per-task ticket mapping.** Each objective is to receive a unique ticket of the form `AMOS-OPS-20261212-<8hex>`, but no six concrete ticket values, child task IDs, parent linkage, or mapping table is supplied. The later reconciliation description states the desired chain but does not define the planned identifiers that would make each child independently traceable before dispatch.

### Improvements acknowledged

- The plan now defines a credit low-water stop (<1000), per-wave spend cap (200), batch spend cap (600), and an observable wave-level budget delta.
- It specifies serial waves of two tasks, explicit task/unknown/parent-composition timeouts, no retry/auto-fill, and wave gates including health/ready, registry revision, container restart stability, and zero unknown/in-flight work.
- Monitoring cadence is specified as 10 seconds, with fail-closed behavior on monitoring read failure.
- Backup creation includes recording path, byte size, SHA-256, TOC parseability, and before/after counts. Restore overwrite remains separately gated by user confirmation.
- The three-way reconciliation section correctly emphasizes per-task correlation and states that aggregate equality cannot substitute for item-level linkage.

### Additional precision still needed

- Define the exact six task IDs and the full objective text in the reviewed plan or a hash-pinned referenced artifact. Include each task's unique ticket and parent/child mapping before any dispatch.
- Specify the backup identifier/path convention and the exact evidence that proves backup integrity and recoverability; `pg_restore --list` proves archive TOC readability, not a successful restore.
- Clarify how the wave totals (`tasks+4`, `dispatches+2`, `delivered+2`, `succeeded+4`) relate to the two child tasks and parent tasks, so expected counters cannot be misinterpreted during reconciliation.

## Manifest / hashcheck

The manifest contains one entry for the plan file, and the hashcheck text reports that file as `OK`. These submitted records are internally consistent at the artifact level. I did not independently recompute the SHA-256 digest.

## Scope and stop state

This is a plan review only. No backup, restore, monitoring, dispatch, provider operation, or reconciliation was executed. Rev7 PASS remains limited to the already-completed wave1 evidence; it does not authorize the remaining six. **Keep all remaining-six dispatches stopped** until the user explicitly authorizes them in the conversation and a revised, fully specified plan passes review.
