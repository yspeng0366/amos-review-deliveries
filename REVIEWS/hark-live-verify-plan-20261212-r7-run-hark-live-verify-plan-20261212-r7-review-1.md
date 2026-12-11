task_id: hark-live-verify-plan-20261212
delivery_sha: 4b04a42e6066f0d28ef59081ef7b8878ae09be39
review_round: 7
run_id: run-hark-live-verify-plan-20261212-r7-review-1
verdict: REVISE
next_action: 补齐截图文件存在性与内容哈希核验、嵌套对象封闭schema及可复现测试夹具/命令；保持通道绑定unverified，修订后重审。方案PASS仍不构成Stage A执行授权。

# Hark live verify plan Rev7 review

## Review basis
Reviewed the immutable delivery commit `4b04a42e6066f0d28ef59081ef7b8878ae09be39` in `yspeng0366/amos-review-deliveries`, not a moving branch tip. Fetched the Rev7 plan, manifest, hashcheck, dispatch input/gate log and script snapshot, evidence validator, validation record, JSON Schema, sample record, and the existing browser-task record. The pending inbox pointer at this delivery SHA identifies task `hark-live-verify-plan-20261212`, round 7, and the same delivery SHA.

## Verdict
**REVISE — Stage A NOT AUTHORIZED.**

Rev7 materially improves the R6 validator design. The single-entrypoint validator runs JSON Schema validation with `FormatChecker` before cross-field validation; malformed input is caught and returns nonzero. The code now checks timezone-aware timestamps, marker/baseline/identity/submission/reply chronology, poll intervals and count, a `reply_seen` event at `reply_at`, no polls after reply, the 180-second bound, reply-text equality, submit-state consistency, screenshot role cardinality, and baseline metadata consistency. The reported positive case and twelve negative cases cover several R6 failure modes. The plan continues to state that channel binding is unverified, Stage A requires contemporaneous explicit user approval, and Stage B requires separate authorization. The dispatch gate snapshot retains mandatory scope/kind matching; the recorded review/plan-review invocation is consistent with the intended plan-only scope.

The following issues still block acceptance of the evidence-validation design:

### R7-1 — Screenshot paths and bytes are never verified
The validator compares the baseline screenshot's `file` and `sha256` strings against the corresponding values in `baseline`, but it never opens any screenshot file, checks that the three files exist, or computes SHA-256 over their bytes. Consequently, nonexistent files and fabricated or stale digest strings can pass as long as the two baseline metadata strings agree. The sample demonstrates this weakness: it uses placeholder filenames and all-zero/all-one/all-two hashes, yet the validation record reports the positive sample as PASS. Add a fail-closed artifact-root/path policy, require each referenced file to exist as a regular file, hash the actual bytes, and compare every screenshot digest (not only the baseline pair). Include tests for missing files, path traversal/out-of-root paths, and content/hash mismatch.

### R7-2 — Nested JSON objects are not closed against unknown properties
The root schema sets `additionalProperties: false`, but nested objects do not. This applies to `baseline`, `identity_check`, each `poll_timeline` item, and each `screenshots` item. Unknown nested fields are therefore accepted despite the stated fail-closed contract. Add `additionalProperties: false` at every object level (or use an equivalent strict schema composition) and add negative fixtures proving unknown keys are rejected at each nested level.

### R7-3 — Validation evidence is not independently reproducible
The validation log records Python/jsonschema versions, a command template containing the placeholder `<record.json>`, and expected exit/output summaries. It does not provide the concrete test harness or fixture files for the positive and twelve negative cases, the exact commands used to run each case, or a complete captured run transcript with final aggregate exit status. The sample itself is illustrative and contains placeholder identifiers/digests. Commit the deterministic fixture set and runner (or exact inline generation commands), record the exact invocation and stdout/stderr/exit code for the aggregate run, and distinguish the reported run from any independent reproduction. This review did not execute the reported test suite.

### R7-4 — Channel/device binding remains unproven (must remain an explicit execution gate)
The browser-task record is still a textual transcription of platform receipt highlights, not a raw platform-exported receipt or independently verifiable task object. It does not bind the browser task to the schema's `browser_task_id`, `tab_ref`, and `thread_ref` fields with a verifiable provenance chain. The Rev7 sample uses a placeholder browser task ID and synthetic references. This does not invalidate the staged proposal as a plan, provided the plan does not claim that device-browser binding is already verified. Keep the binding status **unverified** until a real Stage A evidence package includes a platform receipt/attestation and a stable, cross-linked task/tab/thread identity record. If the platform cannot export screenshots, explicitly label the substitute evidence and do not represent it as screenshot files or hashes.

## Accepted in this round
- R6's reply-observation contract is now represented in code: a `reply_seen` poll event must coincide with `reply_at`, and polls after the reply are rejected.
- Baseline and identity checks are constrained to the marker-generation/submission interval; timestamps without timezone information are rejected.
- The single-entrypoint schema-first validation and exception-to-nonzero-failure handling are directionally correct.
- The plan continues to separate plan review, Stage A user approval, and Stage B authorization. The recorded dispatch gate is scoped to `plan-review`; this is not an execution permission.

## Scope and limitations
This is a static review of the files fetched at the exact delivery SHA. The hashcheck and test transcript were inspected as submitted; their commands and outputs were not independently rerun, and screenshot file bytes or platform task receipts were not available for independent verification. No Hark login, browser action, marker submission, Cue injection, production wiring, or production operation was performed or authorized.

A future plan-review PASS would only accept the plan artifact. It would **not** authorize Stage A execution. Stage A still requires the user's explicit contemporaneous go-ahead; Stage B requires separate authorization and review.
