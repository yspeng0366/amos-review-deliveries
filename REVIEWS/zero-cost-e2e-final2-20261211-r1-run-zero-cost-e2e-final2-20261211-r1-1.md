task_id: zero-cost-e2e-final2-20261211
delivery_sha: 7d34de225177015ca0df1fd6d48c30d774093af0
review_round: 1
run_id: run-zero-cost-e2e-final2-20261211-r1-1
verdict: REVISE
next_action: Execute the fresh final2 pointer under its exact task_id and run_id, capture runner submission plus stable UI reply evidence, then verify its own readback commit and replay suppression in raw ledgers.

# Zero-Cost E2E Final2 Review

## Scope and fixed basis

Reviewed exactly these artifacts at fixed commit `7d34de225177015ca0df1fd6d48c30d774093af0`:

- `parallel/ZERO_COST_E2E_R3_EVIDENCE.md` (blob `1e554e3cb52649f52e3a1a4096e4c0f4dc5c707a`)
- `evidence/ZERO_COST_E2E_FINAL2_RUNNER_RAW.json` (blob `722a16d4b37be00cf7921d8279896da0eac4999e`)
- `evidence/ZERO_COST_E2E_FINAL2_READBACK_RAW.json` (blob `8116c9f5c2b894ee358f2d5aa97958a63c8c8a38`)
- `evidence/ZERO_COST_E2E_R3_RESET_AUDIT.json` (blob `925ec5564522a3947e0f85356085ae320c5eab32`)
- `REVIEWS/zero-cost-e2e-final-20261211-r1-run-zero-cost-e2e-final-20261211-r1-1.md` (blob `1e554e3cb52649f52e3a1a4096e4c0f4dc5c707a` is the evidence report blob; the prior review was fetched separately at this fixed SHA)

The fixed delivery commit is `7d34de225177015ca0df1fd6d48c30d774093af0`. No moving branch was used as the review basis.

## Verdict

**REVISE — the r3 historical evidence and reset audit are materially improved, but the fresh final2 end-to-end run has not been demonstrated.**

The delivery adds the requested reset audit and raw runner/readback exports. Those records help validate the earlier r3 recovery path. They do not contain a completed execution for this review's identity:

- task_id: `zero-cost-e2e-final2-20261211`
- run_id: `run-zero-cost-e2e-final2-20261211-r1-1`

Neither identity appears in the exported watcher rows, runner ledger rows, or readback rows. The exported data instead ends with the previous `zero-cost-e2e-final-20261211` attempt.

## What the new raw evidence establishes

### 1. r3 reset audit

The supplied reset audit records the r3 operator reset at `2026-12-11T09:27:47Z`, including the old conversation's composer draft, context-full banner, before/after watcher and runner states, and preserved r3 run identity. This is useful contemporaneous evidence for the earlier operator reset. It remains a supplied host export, not an independently observed live session, but the previously missing audit artifact is now present.

### 2. r3 runner path

The runner export contains the r3 watcher row and processed-task ledger row. They report:

- watcher state/classification `done`, attempts 2;
- runner ledger state/phase `done`, attempt 2, fencing 2;
- return code 0 and runner result `done`;
- stdout tail containing the review response tail.

This materially strengthens the r3 operational evidence compared with the earlier summary-only bundle. It does not alter the prior finding that the r3 pointer's `ui_confirmed` detail described receipt of the review pointer rather than the runner's own UI submission and stable reply.

### 3. The previous final attempt is a failed runner attempt

The raw runner export contains `zero-cost-e2e-final-20261211` / `run-zero-cost-e2e-final-20261211-r1-1`, not final2. Its runner phases record `submitted` at `2026-12-11T09:31:27.230988Z`, followed by:

- result `failed`;
- error code `UI_TIMEOUT`;
- last error `TimeoutError: reply timeout; last tail:`;
- ledger state `failed`, phase `submitted`, retryable false;
- watcher classification `runner_failed`, state `needs_manual`, recovery owner `operator`, and `ui_may_have_started=true`.

This is direct evidence that the previous final task did not produce a stable runner reply according to the runner's own completion gate.

### 4. Readback committed the previous final review despite the runner timeout

The raw readback export contains a row for `zero-cost-e2e-final-20261211` with outcome `committed`, review commit `4b4894bf16ee8cdba9bcfb2e3dbf943875df69a1`, and replied_at `2026-12-11T09:31:57Z`. Its poll reports one item committed and zero mismatches.

That Git/readback transition does not demonstrate a successful runner UI round trip: the corresponding runner ledger explicitly records `UI_TIMEOUT`. It shows that a review pointer was subsequently replied to and committed through the readback path, but the readback record cannot substitute for the missing runner-stable-reply evidence. This is the same semantic distinction identified in the prior final review.

## Blocking finding — no final2 execution exists in the supplied raw ledgers

The final2 delivery claims that a fresh final round will provide the corrected run-bound proof. However, the raw records supplied at this fixed SHA show:

- watcher rows for the earlier drill, r2, r3, and `zero-cost-e2e-final-20261211`;
- runner processed-task rows for those earlier identities;
- readback rows for the earlier drill, r3, and `zero-cost-e2e-final-20261211`;
- **no watcher row, runner ledger row, or readback row** for `zero-cost-e2e-final2-20261211` / `run-zero-cost-e2e-final2-20261211-r1-1`.

The evidence bundle's "Proof detail requirement" describes what a future final-round pointer must say. It is a specification, not proof that the final2 runner performed that interaction. The final2 inbox pointer is pending at the time of this review and has no run-bound result or committed readback.

Consequently the central requested acceptance evidence is absent. No conclusion about a successful final2 submission, stable UI reply, readback commit, or replay suppression can be drawn from these artifacts.

## Stable-reply code change

The delivery adds a tail-based `ReplyStability` tracker to `watcher/send_pointer.py` and four focused unit tests, including a shrinking-body regression. The change addresses the described virtualized-page body-length failure mode: it looks for a changed page-text tail, absence of a generation marker, and an unchanged tail over consecutive polls.

This is a plausible targeted correction, and the raw export records a deployed `send_pointer.py` SHA-256 matching the stated repository hash. The four tests and deployed hash are reported in the bundle; I did not independently execute the tests or SSH to the runner host. More importantly, the new final2 run has not exercised this correction in the supplied raw evidence.

## Replay and readback assessment

The readback export shows replay polls skipping already committed earlier tasks and a healthy readback status with zero mismatches. This supports idempotent handling of those existing committed records. It does not establish replay suppression for final2, because final2 has no readback row and no initial commit event in the exported ledger.

## Required next action

Run the fresh pointer for the exact final2 task_id and run_id. Supply raw watcher outcome and runner ledger showing the submitted phase, composer-clear confirmation, generation completion, stable reply across polls, and successful runner completion. The final2 pointer's evidence detail must attest to that actual runner interaction, not merely to this review pointer being received in ChatGPT. Then supply the final2-specific replied/committed pointer history, readback row and poll log, result commit ancestry, and subsequent replay observations showing no duplicate UI send or commit.

## Acceptance boundary

The previously accepted F1–F4 code remediation remains accepted at its prior code-review/test scope. The r3 historical recovery evidence is improved by the newly supplied raw records. **Formal E2E acceptance for final2 is not granted.** This review does not imply production readiness, production Hub wiring, Cue integration, credential injection, or authorization for production changes.
