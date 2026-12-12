task_id: cue-waiting-user-recovery-20261212
delivery_sha: 4ac8c058247b904a11a56b46864406bf242d69dc
review_round: 1
run_id: run-cue-waiting-user-recovery-20261212-r1-review-1
verdict: REVISE
next_action: Update the actual worker recovery path so a waiting_user task with a persisted submitted DispatchRecord is re-polled; add TaskService/worker integration regressions for reply collection, exactly-once terminal persistence, no resend, stale-event filtering, and capped genuine waiting.

# Review — Cue waiting_user result recovery

## Verdict

**REVISE — diagnosis is substantially correct; proposed recovery is not yet executable through the current worker path.** This is a fixed-SHA static source/plan review. The submitted 14/14 offline model result is reported by the submitter and was not independently executed in this review.

## Fixed-SHA scope inspected

Delivery: `4ac8c058247b904a11a56b46864406bf242d69dc`

Inspected:
- `parallel/CUE_WAITING_USER_RECOVERY_20261212.md`
- `evidence/cue_waiting_recovery_offline_tests.py`
- `evidence/cue_waiting_recovery_offline_tests_output.txt`
- `evidence/cue_waiting_gate_input.md`
- `evidence/cue_waiting_dispatch_gate_evidence.txt`
- `evidence/MANIFEST_CUE_WAITING_RECOVERY_20261212.sha256`
- Fixed-SHA snapshots: `source_snapshot/app/worker.py`, `source_snapshot/app/tasks.py`, and `source_snapshot/app/adapters/manus_cue.py`.

## Accepted findings

1. The current worker can strand a task in `waiting_user`: `process_task()` exits its polling loop for `waiting_user`; `is_safe_ack()` treats it as a safe acknowledgement; `RESCHEDULABLE` excludes it; and startup `requeue_dispatchable()` only restores dispatched/running/verifying/unknown records with a DispatchRecord. This matches the documented queue/lease/continuation diagnosis.
2. The adapter's current `_waiting_kind(events)` examines the newest status_update without scoping it to the current turn's submission marker. In a reused conversation, a stale earlier waiting event can therefore classify a later turn incorrectly. The proposed marker-window filter addresses the right defect.
3. The no-blind-resend boundary is consistent with the existing TaskService dispatch-record idempotency design. The proposed poll-only recovery for an already-submitted task is directionally correct.
4. The package clearly labels itself PARTIAL and does not claim production deployment or a production-code fix. Its stated 14/14 result is an offline model result, not production-path evidence.

## Blocking finding

### CUE-WAIT-R1-1 — Requeued waiting_user tasks still cannot poll

The proposed repair adds `waiting_user` with a dispatch record to the reschedulable/startup-requeue predicates. But the fixed-SHA `worker.process_task()` still contains this early exit:

```python
if is_terminal(task.status) or task.status in ("waiting_user", "waiting_external", "unknown"):
    break
```

Consequently, even if startup recovery enqueues the waiting_user task, the worker acquires its lease and immediately exits the poll loop without calling `svc.poll()` or `svc.collect()`. It then returns `waiting_user`, which is safe-acked again. The same task remains stranded. The offline model tests `fix_reschedulable()` and `fix_requeue()`, but does not model or invoke this unchanged `process_task()` gate, so the reported 14 tests do not close this path.

**Required correction:** implement an explicit poll-only recovery branch in the actual worker/TaskService path. It must require a persisted DispatchRecord proving submission (and a valid provider_ref / submitted state), permit polling for waiting_user only in that branch, never call dispatch/submit, enforce the recovery cap durably, and stop/park genuine AskUser/confirmation waits. Add integration tests that drive the real `process_task` / queue / TaskService flow from waiting_user through a later stopped+reply observation to terminal collection, and assert one submit total, one terminal transition, no requeue after terminal, and no poll after the cap.

## Additional required coverage before implementation acceptance

- Test marker filtering against the actual adapter method, including missing/invalid timestamps and events exactly on the marker boundary; fail closed when the current-turn window cannot be established.
- Test that a DispatchRecord with a non-submitted or missing provider reference cannot activate recovery.
- Verify the recovery counter/cap survives worker restart and concurrent recovery claims; an in-memory counter alone is insufficient.
- Verify terminal persistence is idempotent under duplicate queue delivery and concurrent workers using the database's actual transition/locking semantics. The offline model's `terminal_transitions` integer is not proof of database exactly-once behavior.

## Scope and authorization

This review covers only the offline diagnosis and repair plan. No production deployment, provider login, credential access, task resend, task-B dispatch, remaining-six ledger change, or external operation was performed. The dispatch-gate evidence authorizes only dispatching this review package within its stated boundary; it does not authorize production repair or recovery execution.

A later implementation review must use a new fixed commit and include actual source changes plus worker/TaskService integration evidence. PASS on this plan would not itself authorize production deployment or recovery execution.
