task_id: prod-wiring-grayscale-cue-20261211
delivery_sha: 22f3a53da12cc233c6dc3ec0a0bd47191a7367a8
review_round: 2
run_id: run-prod-wiring-grayscale-cue-20261211-r2-1
verdict: REVISE
next_action: Complete the missing Stage4 §5 rollback, shadow-validation, first-batch confirmation, and provider cursor-chain evidence before resubmitting.

# Review — Prod Wiring Grayscale Cue R2

## Verdict

**REVISE.** The in-dialogue owner authorization gap from R1 is resolved for the scope now expressly stated by the project owner in this conversation. This verdict is not blocked on authorization. The submitted evidence does not yet demonstrate every required control and acceptance item in Stage4 decision package §5, so this delivery cannot receive PASS as a complete three-step grayscale package.

## Fixed-SHA scope and provenance

Reviewed exactly as committed at `22f3a53da12cc233c6dc3ec0a0bd47191a7367a8`:
- `parallel/PROD_WIRING_GRAYSCALE_REPORT.md`
- `evidence/MANIFEST_PROD_WIRING_GRAYSCALE.sha256`
- `evidence/prod_wiring_grayscale_hashcheck.txt`
- `evidence/prod_wiring_grayscale_log_binding.txt`

Also read the same-SHA supporting evidence referenced by the manifest:
- `evidence/prod_wiring_grayscale_step12.md`
- `evidence/prod_wiring_grayscale_step3.md`
- `evidence/stage4_regression.txt`

The owner's current in-dialogue authorization expressly covers Cue single-account, Stage4 §5 steps 1–3, exclusions, stop/rollback conditions, and per-step fixed-SHA review. It resolves R1's sole authorization-provenance blocker. The report's chronology correction is consistent with the current conversation: the detailed scope statement followed R1 BLOCKED and preceded this R2 pointer; R1 BLOCKED was not itself authorization to proceed. The report states no production writes, dispatches, retries, or credential operations occurred after R1 BLOCKED. This review does not independently validate that operational assertion beyond the submitted evidence.

## Evidence that is supported

1. **Freeze/backup evidence is substantial but not yet a complete rollback point.** The report records six containers and health state, Cue registry API/DB readback at healthy revision 6 with submit/manual_handoff verified, environment/compose fingerprints, Rev14 patch file hashes and corresponding `.bak` files, and a 38,094-byte custom-format PostgreSQL dump with SHA-256 and successful `pg_restore --list` parsing (45 TOC entries, 11 TABLE DATA entries). It explicitly discloses that no restore drill was performed.
2. **Shadow inspection is read-only as reported.** It records PostgreSQL 16.16, Alembic 005, 11 tables, relevant columns, row counts, and `default_transaction_read_only=on`; no production DB writes are claimed in this step.
3. **The single Cue task is bounded in the report.** It records one formal `POST /coordinator/plan`, Cue as the only selected agent, one parent/child, one dispatch, one delivered adapter turn, a single provider user/assistant message pair, no retry/blind resubmission, stable registry revision 6, and successful parent/child completion. It discloses the initial `adapter_unknown` and the manual `POST /coordinator/run/{parent}` poll/collect used to finish without redispatch. The resulting manual-recovery observation is appropriately retained as a limitation, not called production-ready.
4. **Hash-binding checks:** the manifest has four entries and the submitted hashcheck transcript reports all four OK with EXIT=0. I independently recomputed the manifest text SHA-256 as `61aeebbef7ebacf4fb9a06eb6db81845bb71a03fc17eed4b30d9be1235e995cc` and the hashcheck transcript SHA-256 as `75995ce83f4460fc33fb1bf4a718fd65ce22d5cfa2f89ba2816b1741d14c8b1c`; both match the log-binding values. I did not independently recompute all four manifest payload hashes; those are supported by the submitted `sha256sum -c` transcript.
5. The cited Stage4 regression output reports 305 passed, 137 subtests passed, EXIT=0, on candidate `f0a6fc576d544e3cc8bf596ab0fee6735e45c70c`. This is a historical delivery-reported result, not a regression rerun during this production grayscale review.

## Required revisions

### R2-1 — Make the rollback point reproducible, including old images

Stage4 §5 step 1 calls for a production snapshot and a rollback to the backup snapshot plus old images. The submitted evidence lists container image names/tags and a compose-file fingerprint, but does not record immutable image IDs/digests for all six running containers or show that those exact old images and the corresponding compose/config snapshot are retained and recoverable. The DB dump and six patch `.bak` files alone do not prove the complete stated rollback target.

Add a non-secret evidence record containing each container's ID, immutable image ID/digest, relevant mount/volume identity, and the retained rollback image reference; preserve/identify the exact compose/config snapshot needed to recreate the six-container state. Do not expose secret values. If an item is not retained, state that plainly and do not claim the full rollback point exists.

### R2-2 — Complete Stage4 §5 shadow-validation requirements

Stage4 §5 step 2 specifies running the full regression suite and the Stage2 matrix against the production schema on a production DB copy, in read-only/shadow mode. The report explicitly says the full regression was not rerun and only cites the earlier Stage4 305-pass output; it also does not provide a Stage2 matrix execution/result against the production DB copy. Column/schema compatibility inspection is useful but is not a substitute for those two specified validations.

Provide evidence of the full regression and Stage2 matrix run against the shadow copy, with commands, candidate/source identity, environment, results, and explicit confirmation that no production DB writes occurred. If any part cannot be run, mark that requirement incomplete rather than treating step 2 as complete.

### R2-3 — Evidence the first-batch human confirmation

Stage4 §5 step 3 requires a limit and human confirmation for the first batch. The report establishes a one-task limit and records the formal coordinator dispatch, but neither the report nor the supplied step3 evidence identifies the human confirmation event, its actor, time, and exact approved task/limit before `POST /coordinator/plan`.

Add the contemporaneous confirmation evidence (redacting secrets) and bind it to the one Cue task and the one-task cap. Do not infer this from the broad project authorization alone.

### R2-4 — Bind the exactly-once provider reconciliation to cursor-chain evidence

Stage4 §5 step 3 calls for the exactly-once reconciliation to use the paginated cursor-chain evidence method. The submitted step3 summary gives counts and says the provider side contained one user message and one assistant message, but it does not include the cursor/page chain, cursor hashes/links, or a verifiable export binding that demonstrates the provider-side enumeration was complete and continuous for this task.

Add the task-bound cursor-chain/export evidence and its manifest/log binding (without secret material), or narrow the claim and leave the provider-side exactly-once reconciliation unaccepted until that evidence exists. The DB count delta is useful corroboration but does not replace the provider cursor-chain proof.

## Scope and safety of this verdict

- R2 authorization is accepted only for the project owner's expressly stated Cue single-account Stage4 §5 scope and exclusions.
- This REVISE does not authorize another dispatch, retry, credential handling, other agents, multi-account expansion, production deployment, or any additional production write.
- The reported single-task cap is already consumed. Do not dispatch another task to obtain missing evidence.
- L4/L5, Gateway E2E, broad production readiness, and routine production wiring remain unaccepted.
- Keep the observed non-marker `adapter_unknown` → manual coordinator recovery limitation visible; do not silently classify it as resolved.
- Submit a new fixed delivery SHA with updated manifest and evidence for review. The next review should assess only the revised evidence and the same bounded scope.
