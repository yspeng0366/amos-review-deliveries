task_id: hark-live-verify-plan-20261212
delivery_sha: 506817ef7d169852a0366d91b407fb6db8735ee2
review_round: 6
run_id: run-hark-live-verify-plan-20261212-r6-review-1
verdict: REVISE
next_action: 补强证据校验器的结构/时序/轮询闭环与可复核测试命令输出；保留通道绑定 unverified，修订后重审。方案 PASS 不等于 Stage A 执行授权。

# Hark Live Verify Plan Rev6 Review

## Verdict

**REVISE — Stage A remains NOT AUTHORIZED.** Rev6 makes meaningful progress: the gate now binds scope to kind, and a cross-field validator covers several important evidence rules. However, the validator still permits incomplete or internally inconsistent records to pass, and the supplied validation evidence is not independently reproducible from the recorded command/version/output. The staged treatment of device-browser binding is acceptable as a *proposal for a later controlled test*, provided binding remains explicitly unverified until that test's evidence is reviewed. It does not close the binding question now.

This review is against the exact delivery commit `506817ef7d169852a0366d91b407fb6db8735ee2`.

## Fixed-SHA materials reviewed

- `parallel/HARK_LIVE_VERIFY_PLAN_REV6_20261212.md`
- `evidence/MANIFEST_HARK_LIVE_VERIFY_PLAN_REV6_20261212.sha256`
- `evidence/hark_live_verify_plan_rev6_20261212_hashcheck.txt`
- `evidence/hark_plan_rev6_dispatch_input.md`
- `evidence/hark_plan_rev6_dispatch_gate.txt`
- `evidence/dispatch_gate_script_snapshot.py`
- `evidence/hark_stageA_evidence_validator.py`
- `evidence/hark_stageA_evidence_validation.txt`
- `evidence/hark_stageA_evidence_schema.json`
- `evidence/hark_stageA_evidence_sample.json`
- `evidence/hark_browser_task_records_20261212.md`
- `chatgpt-inbox/hark-live-verify-plan-20261212.json` at current master (R6 pointer pending, attempt 0, run_id null)

## Accepted improvements

### R6-1 — Gate scope/kind binding: code-level issue addressed

The script now requires `--scope`, defines an explicit one-to-one allow matrix (`plan-review → review`, `dispatch → dispatch`, `publish → publish`, `cron → cron`), rejects omitted/unknown scope and mismatched kinds before processing the draft, and no longer has the no-scope generic PASS branch. The supplied negative cases cover omitted scope and the key plan-review mismatches. The positive case is `review + plan-review`.

This closes the specific R5 scope-label mismatch in the inspected script. The supplied gate log was inspected but not independently rerun in this review; it remains delivery-provided test evidence, not an independent reproduction.

### R6-2 — Staged binding proposal: acceptable only with explicit non-authorization

Rev6 correctly says the existing task transcription does not prove device-browser binding and keeps the status **unverified**. A plan-stage review may assess whether a narrowly bounded test protocol is sufficiently specified, while the actual binding determination is deferred until the resulting execution evidence is reviewed.

This is acceptable only under the already-established boundary: a future plan PASS is not an instruction to execute. Stage A browser interaction/login/marker action still requires the user's explicit contemporaneous go-ahead after the review; missing platform evidence must yield unknown, and Stage B remains separately authorized. The R5 task records remain narrative transcriptions and are not upgraded to binding proof by this staged proposal.

## Blocking finding

### R6-1 — Cross-field validator still allows incomplete/inconsistent evidence

Static inspection of `hark_stageA_evidence_validator.py` found these gaps:

1. **Poll/reply linkage is not enforced.** It checks that poll timestamps are positive and no more than 15 seconds apart from submission/previous poll, and caps the count at 12. It does not require a `reply_seen` poll, does not require any poll timestamp to reach/observe `reply_at`, and does not reject poll events after `reply_at`. A record can therefore claim a reply timestamp and matching reply text without the polling evidence ever observing the reply.
2. **The 180-second deadline is measured to `reply_at`, not to a verified observed reply.** Because item 1 is open, the validator can accept a timely asserted `reply_at` without a corresponding observed reply event.
3. **Baseline and identity timestamps are not tied into chronology.** It does not require `baseline.checked_at` and `identity_check.checked_at` to precede submission, nor validate their relationship to marker generation. This weakens the same-run evidence chain.
4. **Record shape/type validation is delegated but not demonstrated.** The Python validator directly indexes required keys and calls `datetime.fromisoformat`; malformed/missing fields or wrong types can raise uncaught exceptions instead of producing a controlled FAIL. It does not itself invoke the JSON Schema validator. The report says every real record must pass both schema and validator, but does not provide a combined wrapper/command that guarantees this order and fails closed if schema validation is skipped.
5. **Timezone/format consistency is not enforced.** `fromisoformat` accepts naive timestamps; mixed naive/offset-aware timestamps can raise an exception. The schema's `format: date-time` enforcement depends on the external JSON Schema validator configuration, which is not identified in the evidence.

Required fix: make the validation entrypoint fail closed on malformed shape/types and exceptions; validate schema and cross-field rules in one documented command; require a `reply_seen` event at or after submission and at/before `reply_at` (or define an equally explicit observation contract); ensure all poll events are ordered and bounded by the deadline; tie baseline/identity timestamps to the submission chronology; require timezone-aware timestamps; and emit controlled nonzero failures for malformed records.

## Evidence and reproducibility limits

- Manifest and hashcheck contents were inspected as submitted. Hashes were not independently recomputed in this review.
- Gate script and validator were statically inspected; neither was independently executed.
- `hark_stageA_evidence_validation.txt` lists one positive and six negative outcomes, but omits the exact validator command, Python/dependency or JSON Schema validator version, schema-validation invocation/configuration, stdout/stderr transcript, and execution exit summary. The text is useful as a test summary but not independently reproducible test evidence.
- The sample remains illustrative and contains placeholder task ID and all-zero/all-one/all-two hashes; it is not a real execution record.
- The browser task record remains the same platform-receipt transcription from Rev5, without raw platform export, immutable task event evidence, or stable session/tab linkage. Rev6 appropriately keeps binding unverified; this finding is not closed.

## Authorization boundary

This is a plan review only. No Hark login, browser action, marker generation/submission, dispatch, production wiring, or Stage B transport was performed or authorized. A future PASS may only accept the plan's bounded design; Stage A still requires the user's explicit contemporaneous approval before any action. Device-browser binding can only be marked verified after a separate review of the actual run evidence. Stage B requires separate authorization and review.
