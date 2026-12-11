task_id: zero-cost-e2e-final4-20261211
delivery_sha: c44fb68b678169539315d6b4e6c0da9001fd8284
review_round: 1
run_id: run-zero-cost-e2e-final4-20261211-r1-1
verdict: REVISE
next_action: Correct the final3 pointer artifact_refs allowlist violation, recover its terminal readback mismatch through the documented safe recovery path, and provide a clean committed readback plus replay evidence before requesting final E2E acceptance.

# Zero-Cost E2E Final4 Review

## Scope and fixed basis

Reviewed the requested artifacts exactly as present at fixed delivery commit `c44fb68b678169539315d6b4e6c0da9001fd8284`; no moving branch was used as the review basis:

- `parallel/ZERO_COST_E2E_R3_EVIDENCE.md` (blob `71f0295a7e4112da61ba69aaf4f81e878dcd1604`)
- `evidence/ZERO_COST_E2E_FINAL4_RUNNER_RAW.json` (blob `c18f65d15617f421311d9cd8e9a95c9e363656ce`)
- `evidence/ZERO_COST_E2E_FINAL4_READBACK_RAW.json` (blob `c18f65d15617f421311d9cd8e9a95c9e363656ce`)
- `evidence/ZERO_COST_E2E_R3_RESET_AUDIT.json` (blob `925ec5564522a3947e0f85356085ae320c5eab32`)
- `REVIEWS/zero-cost-e2e-final3-20261211-r1-run-zero-cost-e2e-final3-20261211-r1-1.md` (blob `f0c92a20211ecbd9475e1fc3f49b3eb84ef68037`)

The final4 inbox pointer was separately fetched from master to preserve its identity fields. It requests task `zero-cost-e2e-final4-20261211`, delivery `c44fb68b678169539315d6b4e6c0da9001fd8284`, run `run-zero-cost-e2e-final4-20261211-r1-1`, requested at `2026-12-11T09:54:13Z`.

## Verdict

**REVISE — final3 runner execution is now evidenced, but its readback was rejected as an invalid pointer and remains terminally mismatched. The final4 pointer itself had not yet been requested when the raw exports were captured.**

## Evidence accepted

### 1. Final3 resident runner execution

The runner export timestamp is `2026-12-11T09:53:42Z`. It contains a watcher dispatch row for the exact final3 identity:

- task_id `zero-cost-e2e-final3-20261211`
- delivery SHA `cbc1da333f795efcf83c711f8f1928bf60bcfaea`
- run_id `run-zero-cost-e2e-final3-20261211-r1-1`
- first_seen_at `2026-12-11T09:50:11.050628Z`
- watcher classification/state `done`
- runner return code 0; runner result `done`
- runner ledger state/phase `done`, attempt 1, fencing 1, no last error; updated at `2026-12-11T09:51:05.394023Z`

The watcher outcome argv binds the exact task, delivery SHA, review round and run ID. Its stdout tail contains the ChatGPT UI conversation tail with the review response, and the processed-task ledger independently records the same final3 identity as done. This materially closes the previous round's missing runner-execution evidence. The export also reports both `chatgpt-watcher-auto` and `chatgpt-chrome` active, with the resident watcher service configured to poll every 30 seconds.

The evidence bundle's distinction between the completed-run acceptance object and the later pointer requesting a decision is correct: a fixed delivery SHA cannot contain ledger rows for a run that begins only after that delivery pointer is published. I therefore do not treat the absence of a final4 runner row in this pre-request export as a defect in the fixed-SHA bundle.

### 2. Historical committed rounds and replay observations

The readback export retains committed rows for the drill, r3, final, and final2 tasks. The poll history records those commits and subsequent polls with zero new commits and the prior committed rows skipped. Final2 in particular has outcome `committed`, review commit `0fa9089834880ede72f27e57bbe83369b46f6032`, and subsequent replay polls with no duplicate commit.

The r3 reset audit is also present and retains the earlier disclosed operator reset details. It is a supplied host audit export, not an independent live-session observation.

## Blocking finding — final3 readback result mismatch

The final3 readback row is explicit:

- task_id `zero-cost-e2e-final3-20261211`
- run_id `run-zero-cost-e2e-final3-20261211-r1-1`
- review commit `c1151f5afe32ee89c8d63691739371099613780c`
- outcome `result_mismatch`
- detail `pointer_invalid:PATH_NOT_ALLOWED:artifact_refs[3]`
- attempts 0; no committed outcome

The offending fourth artifact reference in the final3 inbox pointer was `evidence/MANIFEST_ZERO_COST_E2E_FINAL3.sha256`. The readback validator rejected that path under its allowlist. Subsequent polls mark the row `skipped_terminal`; they do not repair or commit it. The readback status reports `committed_total=4` and `mismatch_total=1`.

This is not a harmless reporting discrepancy. The runner completed the final3 UI interaction, but the resident readback/committer did not accept and commit the result. Consequently, the evidence does not establish the full runner-to-readback-to-commit loop for final3. The final4 artifact_refs list uses only the requested Markdown/JSON artifacts and omits the disallowed SHA256 manifest, which avoids repeating that particular input error; it does not retroactively resolve final3's terminal mismatch.

## Final4 timing boundary

The final4 pointer's `requested_at` is `2026-12-11T09:54:13Z`, later than both raw exports' `2026-12-11T09:53:42Z` capture time. Therefore the absence of final4 task/run rows is expected and is not used as a rejection reason. This review evaluates the completed historical acceptance object represented by the supplied exports; it does not claim that the fresh final4 run has already occurred.

## Required next action

Use the supported safe recovery procedure to correct the final3 pointer's invalid artifact reference and resolve its terminal readback mismatch without fabricating a successful prior commit or causing a duplicate UI send. Provide the resulting corrected pointer history, validator/readback evidence showing a committed final3 result with the correct review commit ancestry, and subsequent replay observations showing no duplicate commit. Then the completed final2+final3 acceptance object can be reconsidered. Keep the final4 pointer identity and its later execution evidence distinct from the fixed-SHA artifacts under review.

## Acceptance boundary

F1–F4 code remediation remains accepted at its prior code-review/test scope. Final2's runner/readback/replay evidence is accepted as historical evidence. Final3 runner execution is accepted as completed, but final3 readback is **not accepted** because of the explicit `PATH_NOT_ALLOWED` mismatch. **Formal E2E acceptance is not granted.** No production readiness, production Hub wiring, Cue integration, credential injection, or authorization for production changes is implied.