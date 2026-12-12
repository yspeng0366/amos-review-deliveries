task_id: cue-expansion-batch4-20261212
delivery_sha: d11e0369602c51f17c993cbdba91d24bfa0baa3e
review_round: 14
run_id: run-cue-expansion-batch4-20261212-r14-review-1
verdict: REVISE
next_action: 补强provider路验收：必须校验provider_ref/ticket绑定、task.detail成功与终态、目标工单marker事件及预期user/assistant事件；扩展负测覆盖空事件/错ref/404后再送审。另补resume账本锚点语义校验与真实快照负测。

# Cue Expansion Batch 4 Remaining-6 Plan Rev14 — Review

## Verdict

**REVISE — offline plan/code review only.** Rev14 materially improves the resume guard, SQL parameter handling, and request-id checks. The submitted offline suite reports 52/52 passing, but the provider reconciliation still has a false-pass path: it verifies pagination and event-ID uniqueness without proving that the scan belongs to the expected provider task or contains the expected ticket's actual marker conversation. Therefore the three-way reconciliation is not yet a reliable acceptance gate.

No task3–task8 dispatch, production connection, backup/restore, credential access, or Cue operation was performed by this review. A review PASS would only permit the next authorized step under the existing plan; this review does not grant dispatch permission.

## Fixed delivery inspected

- Commit: `d11e0369602c51f17c993cbdba91d24bfa0baa3e`
- Plan: `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV14.md`
- Code snapshots: `evidence/cue_batch4_orchestrator_snapshot.py`, `evidence/cue_batch4_vps_helper_snapshot.py`
- Tests/output: `evidence/cue_batch4_rev14_offline_tests.py`, `evidence/cue_batch4_rev14_offline_tests_output.txt`
- Gate and integrity materials: Rev14 gate input, dispatch-gate output, manifest, and hashcheck.

## Accepted improvements

1. Resume path now requires the declared ledger schema and batch identity, a continuous reconciled task prefix, fixed ticket/title/wave mapping, confirmation identity, distinct parent/child/provider refs, wave pass records, count/credit anchors, six-container baseline, and backup metadata. Invalid existing ledgers refuse without falling through to a fresh baseline/backup path.
2. Dynamic SQL values are no longer interpolated into SQL text. The helper uses psql quoted-variable placeholders and validates request IDs as UUIDs and task IDs against a restricted character set before query execution.
3. Request-ID reconciliation now checks delivered/submitted cardinality and equality, global uniqueness, submitted provider_ref equality, and scan pagination/event-ID uniqueness.
4. The submitted test output records 52/52 passing and EXIT=0. This is accepted as submitter-provided evidence only; it was not independently rerun in this review.

## Blocking findings

### CUE-R14-1 — Provider scan can pass without proving the expected task or marker conversation

In `request_id_problems(ch, provider_ref, scan)`, the scan is accepted when it exists, `last_has_more` is false, and `unique_event_ids == total_events`. It does not verify:
- `scan.provider_ref == provider_ref` and `scan.ticket == expected ticket`;
- `task_detail_http == 200` or an acceptable terminal `task_status`;
- that `marker_events` contains the expected ticket/marker event(s), including the expected user and assistant sides.

`provider_scan()` computes `marker_events`, `user_count`, `assistant_count`, `task_detail_http`, and `task_status`, but the reconciliation caller does not assert these fields. The current positive fixture `SCAN_OK` contains only pagination and count fields, demonstrating that an empty scan with no task identity or marker events passes the provider portion. A wrong provider scan, task-detail 404, or zero marker events can therefore pass this gate if the database/request-id checks happen to match.

**Required:** bind the scan to the exact `provider_ref` and ticket; fail closed on task-detail HTTP failure or unacceptable status; require the expected marker event identity and expected user/assistant event counts (or an explicitly justified equivalent). Add negative tests for wrong provider_ref, wrong ticket, task-detail 404/nonterminal state, empty marker_events, and missing user/assistant marker event. The tests must exercise the actual reconciliation predicate, not only a helper with an underspecified fixture.

### CUE-R14-2 — Resume-ledger anchor checks remain mostly shape checks

The validator verifies that `global_delta` is a dict but does not validate its expected numeric keys/values or continuity against `counts_before` and `baseline_after`. It also checks only that `credits_before` and `credits_after.total` are numeric; it does not bind each wave's before-credit anchor to the preceding wave's after-credit anchor. The cumulative credit test checks only `credits_segment_start - prev_credits > 600`, so an impossible increase (negative drop) is accepted. Backup validation checks bytes, SHA string shape, and pg_restore-list exit code, but does not require the recorded backup path/mode or bind the backup metadata to a verifiable artifact.

These gaps are secondary to CUE-R14-1 but matter because this validator is the only gate before resuming a partially completed batch. Extend it to validate the semantic relationships and fail closed on impossible/contradictory anchors; add mutation tests for each relation.

## Evidence grading and limitations

- Static inspection was performed against the exact delivery commit above.
- The 52/52 test output, manifest, hashcheck, and gate output are submitter-provided artifacts. No independent rerun or SHA-256 recomputation is claimed.
- The production source schema paths are documented in the submitted test header, but this review did not independently query production or verify the live database schema.
- No production state was read or changed.

## Required resubmission

Address CUE-R14-1 and CUE-R14-2, add the negative controls listed above, preserve the no-dispatch-before-review-PASS boundary, and submit a new fixed commit for review.
