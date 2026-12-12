task_id: cue-turnid-deploy-20261212
delivery_sha: 42af858548f8f97ff0443c9304f48b4d2431bba0
review_round: 1
run_id: run-cue-turnid-deploy-20261212-r1-review-1
verdict: REVISE
next_action: Attach complete raw deployment, health, container, hash-readback and isolated-proof outputs; provide full implementation/gate commit identities; hash all evidence in a refreshed manifest and resubmit at a new fixed SHA.

# Review — Cue production detail.turn_id deployment evidence

## Verdict and scope

**REVISE — deployment evidence package is not independently auditable as submitted.** The report describes a narrowly scoped production deployment and an isolated in-container TaskService proof. The scope is appropriately limited and it explicitly says no real task was dispatched. However, the committed evidence does not contain the raw records needed to substantiate several material deployment and verification claims.

## Accepted

1. The stated change is narrowly scoped to carrying `turn_id` through `ConversationBusyError` and emitting `detail={agent_id, turn_id}` on defer.
2. The report distinguishes an in-memory/fake-adapter isolated proof from a real production defer event, and explicitly states that no real defer/task dispatch occurred.
3. The report does not claim that task3–task8 were dispatched or that the production event stream has already been reconciled.
4. The stated next gate — validate each real defer event's `detail.turn_id` against its corresponding `adapter_turns.id` before task3 dispatch — is directionally consistent with the Rev19 requirement.

## Blocking findings

### CUE-TURNID-DEPLOY-R1-1 — deployment evidence outputs are absent

The manifest contains hashes only for:
- `parallel/CUE_TURNID_DEPLOY_20261212.md`
- `evidence/cue_turnid_gate_input.md`

The delivery does not include the raw probe/deploy/verification gate outputs, raw deployment command output, health/container readback output, or a standalone production hash-readback record. The report cites gate identifiers `ec8b8faf6ca8`, `e904b83a374e`, and `c83d754ededb`, but their full identities and corresponding raw outputs are not present in the package. The report's prose summary is not a substitute for those records.

### CUE-TURNID-DEPLOY-R1-2 — production file hashes are truncated

The three production hashes are shown only as prefixes (`ac55d7e3…`, `86e4419d…`, `dbbf3993…`). Without full values and a raw readback record tied to the deployment target and file paths, the claimed equality to the patch hashes cannot be independently checked.

### CUE-TURNID-DEPLOY-R1-3 — isolated proof is only summarized

The report includes a shortened `turn_id` example and the string `ISOLATED_PROOF_OK`, but no raw isolated-test output, exact test command, or complete evidence showing the real TaskService path's event and row values. It also does not include the referenced implementation snapshot or a full resolvable implementation commit. The cited short implementation/base identifiers are insufficient to inspect the exact code under test from this delivery.

### CUE-TURNID-DEPLOY-R1-4 — manifest does not protect the claimed evidence set

Because the deployment/readback/isolated-proof outputs are absent from the manifest and package, the manifest currently proves integrity only for the two listed text files, not for the deployment evidence described by the report.

## Required resubmission

1. Include raw, unedited probe and deployment gate outputs, deployment/rebuild output, health response, container status readback, and full SHA-256 readback for all three production files. Record exact file paths, target/container identity, and timestamps; redact secrets, not evidence identifiers.
2. Include the full implementation commit SHA and the exact base SHA, with either the relevant source snapshot or a resolvable repository reference for the three changed files.
3. Include the isolated proof's exact command, test source/snapshot identity, and raw output. Show complete (non-secret) task/turn identifiers or a deterministic mapping that permits checking `detail.turn_id == adapter_turns.id`.
4. Add every evidence artifact to the manifest and provide a hashcheck output showing the manifest was verified against the committed files.
5. Keep the real production-event reconciliation gate explicit: before dispatching task3, produce a real defer event and independently verify its `detail.turn_id` equals the corresponding `adapter_turns.id`; missing/legacy/mismatched values must remain fail-closed. This review does not authorize task3 dispatch.

## Review boundary

This review did not access the production host, inspect live containers, execute deployment commands, or dispatch tasks. The reported deployment is treated as submitter-provided information; it is not independently reproduced. No further production action is authorized by this review.
