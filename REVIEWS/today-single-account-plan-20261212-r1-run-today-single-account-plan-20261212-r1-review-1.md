task_id: today-single-account-plan-20261212
delivery_sha: aa9a929170180f79ab41f2f85ffc8b3fdb734929
review_round: 1
run_id: run-today-single-account-plan-20261212-r1-review-1
verdict: REVISE
next_action: Make marker comparison byte-for-byte/exact-string strict without trimming, add leading/trailing-whitespace negative tests, rerun and resubmit the fixed offline package.

# Review — Today domestic single-account plan

## Verdict and scope

**REVISE — offline plan and test-artifact review.** The overall route classification and authorization boundaries are sound, but the submitted offline ledger does not implement the plan's exact-marker acceptance rule. This is a substantive mismatch in the evidence offered for the single-marker verification design.

## Accepted

1. The plan identifies Today domestic edition separately from same-name products and does not mistake a client-direction MCP connection for an inbound AMOS task interface.
2. It preserves the current registry state as unverified/manual_handoff and automation-blocked. The Google Today authorization is explicitly excluded as evidence for this product/account.
3. The route hierarchy is sensible: official inbound API/MCP/Webhook if one becomes available; an official user-bound conversation entry only after terms, account ownership, and inbound direction are verified; otherwise structured manual handoff, never misrepresented as automatic integration.
4. The plan keeps single-marker execution behind contemporaneous user authorization and user-performed login, and does not claim that this offline package establishes a real account or connection.
5. The submitted seven-test output reports a successful run of the in-memory simulation. This is submitter-reported evidence; it was not independently rerun during this review.

## Blocking finding — TODAY-PLAN-R1-1: marker comparison is not exact

The plan states that the reply marker must match exactly/逐字相等. However, `evidence/today_ledger_offline_tests.py`, method `Ledger.reply()`, compares:

```python
if text.strip() != row["marker"]:
...
row["reply"] = text.strip()
```

This normalizes away leading and trailing whitespace. For a prepared marker `M`, a reply of `" M "` is accepted as `succeeded`, despite not being an exact match. The happy-path and mismatch tests do not cover this boundary. Consequently, the seven passing tests do not establish the exact-match property claimed by the plan.

## Required correction

1. Compare the received marker without trimming or other normalization. Preserve the received value in the ledger for evidence; any presentation normalization must not affect the acceptance decision.
2. Add negative tests for leading whitespace, trailing whitespace, both, and other normalization variants the implementation might perform. Each must remain non-success/unknown.
3. Keep a positive exact-match test and reconcile only the exact received marker.
4. Rerun the offline suite and include the updated source, raw output, and manifest hashes in a new fixed-SHA delivery.

## Evidence and boundary

The plan, offline ledger source/output, manifest, dispatch-gate input/output, and registry card snapshot were inspected at the fixed delivery SHA. The manifest is a submitted integrity record; no independent local hash recomputation or test execution is claimed. Dispatch-gate PASS is limited to dispatching the offline draft and is not evidence of Today platform acceptance.

No login, account action, message send, production connection, or credential access was performed. Today must remain unverified/manual_handoff/BLOCKED for automation until separately evidenced and reviewed.
