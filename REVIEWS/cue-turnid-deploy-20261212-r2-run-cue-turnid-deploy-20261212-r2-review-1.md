task_id: cue-turnid-deploy-20261212
delivery_sha: 7786a94ecea409ad12b6d2181929c1cf77e78a78
review_round: 2
run_id: run-cue-turnid-deploy-20261212-r2-review-1
verdict: REVISE
next_action: Preserve contemporaneous raw deployment/rebuild command output and the exact isolated-proof command/test identity plus standalone raw test output; do not treat a later read-only health/hash readback as a substitute for the missing deployment-time record.

# Review — Cue production detail.turn_id deployment evidence Rev2

## Verdict and scope

**REVISE — the evidence package is substantially improved and closes the hash/source-identity gaps, but it still does not fully satisfy the R1 requirement for contemporaneous deployment and isolated-proof execution records.** This review is against fixed delivery SHA `7786a94ecea409ad12b6d2181929c1cf77e78a78`. The claimed production deployment is treated as submitter-provided; it was not independently reproduced.

## R1 findings reassessed

### Closed: full implementation and baseline identity

The report now supplies full implementation SHA `e6a46c94bbf64c617db5402443230257e777bd49` and baseline SHA `ad9f5e4d39813aa7be8c6955cb534ff660bd36bd`, plus a committed source diff. The diff shows the intended propagation of `turn_id` and `agent_id` through `ConversationBusyError` into `dispatch_deferred_conversation_busy.detail`, and extends the turn-isolation test to compare the defer event's turn_id with the deferred AdapterTurn primary key.

### Closed: full production file hashes and post-deployment readback

The new raw readback records six running containers, a healthy `/health` response, and full SHA-256 values for all three production files. Those values match the listed patch hashes exactly. This is materially stronger than the truncated prefixes in R1.

### Closed: manifest coverage of the submitted evidence

The refreshed manifest includes the report, gate records, rerun record, patch hashes, readback, source diff, and hashcheck. The committed hashcheck lists each manifest entry as OK. This is submitter-provided integrity evidence; no independent local recomputation is claimed.

### Partially closed: gate identity and raw gate records

The package includes full gate-log lines with timestamps, gate version, payload counts, risk scores, and full payload hashes, plus the corresponding draft inputs and rerun outputs. The rerun notes correctly distinguish payload hash changes for probe/verify from the stable deployment-draft hash. The logs show gate PASS for dispatch scope only; this is not proof of platform acceptance or proof that a production command succeeded.

## Remaining blockers

### CUE-TURNID-DEPLOY-R2-1 — deployment-time command output remains absent

The report explicitly states that the original deployment command output was not retained and substitutes a fresh read-only collection at 05:08:09Z. That readback supports the present-tense claims that the containers are running, health is OK, and the deployed files currently match the patch hashes. It does **not** establish the exact deployment/rebuild/restart command's exit status, what was actually executed at deployment time, or whether an intermediate failure/retry occurred before the later readback.

R1 specifically required raw deployment/rebuild output. A later read-only readback is useful corroboration but is not an equivalent historical execution record. Preserve the original command transcript/runner output if recoverable, with timestamp, target/container identity, command identity, and exit status. If it is irrecoverable, state that limitation plainly and provide a new, separately authorized auditable deployment record rather than retroactively treating the readback as the original.

### CUE-TURNID-DEPLOY-R2-2 — isolated proof lacks standalone reproducible invocation record

The readback file contains the isolated in-container output and the deterministic equality `detail.turn_id == adapter_turns.id`, but the package does not provide a standalone exact command line, test invocation identity, and separately attributable raw test output. The source patch includes the test change, which is useful, but a source diff plus a success string is not a complete reproducibility record.

Add the exact isolated proof command (including working directory and test selector/script identity), the source/test commit identity, and unedited raw output with exit status. Keep the proof isolated to an in-memory database and fake/busy adapter, as currently described; do not write production data or send a real task for this evidence step.

## Real-event reconciliation gate remains open

The report correctly retains the requirement that, before task3 dispatch, a real `dispatch_deferred_conversation_busy` event must be independently checked so `detail.turn_id` equals its corresponding `adapter_turns.id`. Missing, legacy, or mismatched values must fail closed. The isolated fake-adapter proof does not satisfy this real-event gate, and this delivery does not authorize task3–task8 dispatch.

## Evidence assessment

Inspected at the fixed SHA:
- `parallel/CUE_TURNID_DEPLOY_REV2_20261212.md`
- refreshed manifest and hashcheck
- gate log lines, gate reruns, and all five gate draft inputs
- full implementation diff and patch-hash list
- raw post-deployment readback

The evidence package is substantially more auditable than R1. The hashcheck and all reported test/gate results remain submitter-provided; no independent remote host access, test rerun, or hash recomputation is claimed.

## Required next revision

1. Supply the contemporaneous deployment/rebuild transcript and exit status if recoverable; otherwise explicitly retain the historical evidence gap and arrange a new separately authorized, fully logged deployment record if needed.
2. Supply the exact isolated proof command and a standalone raw output/exit status tied to the source/test identity.
3. Keep the real defer-event correlation gate closed until a real event is independently reconciled. No task3–task8 dispatch based solely on this package.

## Boundary

This review did not connect to the production host, inspect live containers, execute deployment commands, access credentials, or dispatch tasks. The report's deployment/readback claims are reviewed as submitted evidence only. This review does not authorize further production changes or task dispatch.
