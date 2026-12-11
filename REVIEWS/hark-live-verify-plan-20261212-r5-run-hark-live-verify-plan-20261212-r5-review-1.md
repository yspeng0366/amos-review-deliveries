task_id: hark-live-verify-plan-20261212
delivery_sha: 2f424b6554f42e0fc1b90aa3dc2baf7a3829d79c
review_round: 5
run_id: run-hark-live-verify-plan-20261212-r5-review-1
verdict: REVISE
next_action: 补可核验的平台 device-browser 任务回执/会话绑定证据；补强 schema 与真实校验输出；让 gate 将 scope 与允许动作机械绑定并拒绝错配后重审。

# Hark Live Verify Plan Rev5 Review

## Verdict

**REVISE — Stage A remains NOT AUTHORIZED.** Rev5 closes part of the documentation gaps from R4, but does not establish an independently auditable device-browser channel binding, a complete machine-enforced evidence contract, or an authorization-enforcing dispatch gate. This is a review of the exact delivery commit `2f424b6554f42e0fc1b90aa3dc2baf7a3829d79c`; it is not a finding that the claimed browser tasks did not occur.

## Fixed-SHA materials reviewed

- `parallel/HARK_LIVE_VERIFY_PLAN_REV5_20261212.md`
- `evidence/MANIFEST_HARK_LIVE_VERIFY_PLAN_REV5_20261212.sha256`
- `evidence/hark_live_verify_plan_rev5_20261212_hashcheck.txt`
- `evidence/hark_plan_rev5_dispatch_input.md`
- `evidence/hark_plan_rev5_dispatch_gate.txt`
- `evidence/dispatch_gate_script_snapshot.py`
- `evidence/hark_browser_task_records_20261212.md`
- `evidence/hark_stageA_evidence_schema.json`
- `evidence/hark_stageA_evidence_sample.json`
- `evidence/hark_stageA_evidence_validation.txt`
- `chatgpt-inbox/hark-live-verify-plan-20261212.json` (the delivery-SHA version is R4; current master inbox is R5 pending, attempt 0, run_id null)

## Accepted improvements

1. Rev5 explicitly discloses that the platform does not expose raw browser screenshots or tool-call logs to the assistant, and says missing evidence must remain unknown rather than be represented as screenshots.
2. It adds a JSON Schema, illustrative complete sample, and a validation note; the schema captures several useful field formats and limits, including marker shape, poll count, screenshot hash shape, and verdict enum.
3. The gate snapshot now accepts a scope argument and prints a plan-review-specific restriction message; an unknown scope is shown as rejected in the supplied log.
4. The plan retains the boundary that Stage A requires a PASS review plus the user's explicit contemporaneous go-ahead, and Stage B requires separate authorization.

## Blocking findings

### R5-1 — Device-browser task records still do not independently establish channel/session binding

`hark_browser_task_records_20261212.md` is explicitly a “platform receipt transcription” and narrative summary, not a raw platform receipt/export. It contains task IDs, asserted target “device” browser, approximate minute-level time ranges, action summaries, and a ChatGPT conversation URL. It does not provide a platform-signed/exported task object, tool/task event IDs, tab/session identifiers, browser identity proof tied to the user's device, or captured page-state artifacts/hashes.

The R4 inbox entry cited by the record is only a ChatGPT UI submission receipt for the R4 review pointer. It is not a receipt for the Hark browser task, and cannot prove that the claimed browser task used the same device-browser session or that the task's page observation and pointer submission were part of one continuous session. The R5 inbox entry on current master is pending with `run_id: null`; it supplies no independent R5 runner submission evidence either.

The platform limitation is appropriately disclosed, but disclosure does not close the evidence gap. Minimum acceptable alternative if raw logs/screenshots are unavailable: a platform-generated task receipt with immutable task ID, explicit target-browser/device classification and task start/end/result; stable tab/thread/session references or platform attestation linking the actions to the same task/session; and an independently observable submission receipt tied to the same task, with timestamps and a verifiable message identifier. If the platform cannot expose those fields, retain “device-browser channel binding unverified” and do not use these records as proof of binding.

### R5-2 — Schema/sample/validation do not yet enforce the claimed same-run audit constraints

The schema is a useful start, but it does not encode several constraints claimed in the plan or validation note:

- No 180-second overall deadline or maximum 15-second polling interval is encoded; `poll_timeline.maxItems=12` alone does not enforce either.
- No cross-field rule requires `reply_text == marker`, chronological ordering, reply time after submission, or that `verdict=succeeded` is incompatible with `submit_state=unknown`.
- Screenshot entries are not constrained to exactly one each of baseline/submit/end; duplicate roles are accepted. The baseline object's screenshot/hash is not required to match the baseline screenshot entry.
- Nested objects do not consistently set `additionalProperties: false`; `format: date-time` checks depend on a validator configured to assert formats.
- The sample uses conspicuously illustrative values (zero/one/two-filled hashes and a placeholder browser task ID), and the validation record only says “sample validation: PASS”. It omits the actual validator command, validator/version, schema draft/format settings, stdout/stderr, exit code, and explicit results for the cross-field rules.

The sample is correctly labeled illustrative, but that means it is not evidence of a real run. Add schema-level constraints where expressible and a versioned validator for cross-field/time/hash/file checks; include the exact command, tool/version, actual output and exit status. Preserve the rule that unavailable screenshot artifacts are marked unknown rather than assigning placeholder hashes.

### R5-3 — Gate scope is still descriptive, not an enforced authorization policy

In `dispatch_gate_script_snapshot.py`, `SCOPES` maps names to output strings. The selected scope is only checked for membership and printed after the generic content checks. It is not bound to `--kind` or to an allowed action set. The supplied positive test itself runs `--kind=publish --scope=plan-review` and returns PASS. The same script also returns the generic “PASS，可以发送/落盘” when scope is omitted, and the docstring still says “PASS 才许发” while its usage text does not document `--scope`.

The negative test only proves that an unknown string such as `stageA-login` is rejected. It does not prove that a known but unauthorized combination (for example, publish/dispatch/cron under plan-review scope) is rejected, nor that a caller cannot omit scope and obtain the generic PASS. As written, the scope text can be attached to an operation without constraining that operation.

Make scope mandatory, define an explicit allowed `kind`/action matrix, reject mismatched combinations (including publish/dispatch/cron with plan-review), remove the generic permissive PASS path, and update the docstring/usage. Add negative tests for omitted scope and every prohibited combination. A gate PASS must mean only the exact mechanically enforced action set.

## Verification limits

- The commit metadata and listed file contents were fetched at the fixed delivery SHA.
- The manifest and supplied hashcheck were inspected as submitted; hashes were not independently recomputed in this review.
- The dispatch gate and JSON Schema validator were not independently executed. The supplied positive/negative gate log and “sample validation: PASS” are treated as delivery claims, not independent reproductions.
- No browser task was started, no Hark login or marker was performed, and no dispatch/production action was attempted.

## Authorization boundary / next step

This verdict does not authorize Stage A login, marker generation or submission, browser interaction, production wiring, or Stage B transport. Even after a future PASS, Stage A still requires the user's explicit contemporaneous approval immediately before execution. Stage B remains a separate authorization and review item.
