task_id: prod-wiring-grayscale-cue-20261211
delivery_sha: 1451d4dcd3f542f33e2cb4fb12225f5594a1132d
review_round: 4
run_id: run-prod-wiring-grayscale-cue-20261211-r4-1
verdict: REVISE
next_action: Run the candidate's production-schema-compatible Stage2 subset against an isolated restored Alembic-005 DB copy, or retain the current partial acceptance without claiming Stage4 §5 step 2 complete.

# Review — Prod Wiring Grayscale Cue R4

## Verdict

**REVISE.** Rev4 closes the R3 first-batch-confirmation reporting issue by explicitly recording the control as not evidenced and limiting Step 3 acceptance; it does not fabricate a retrospective approval or dispatch another task. The new candidate-shadow artifact also materially improves the evidence: it identifies candidate source commit `766a598cc3c3027ad414552d191ba9decf5f680e`, restores the production DB backup into isolated PostgreSQL, and demonstrates candidate SQL/ORM reads of Cue and task rows.

One material Stage4 §5 step-2 gap remains: the complete 27-test Stage2 matrix was run against the **candidate schema**, not the restored production Alembic-005 schema. The production-schema check is an ORM/read probe, not the applicable Stage2 matrix. Candidate-only features can be excluded from this grayscale acceptance scope, but that exclusion does not establish that the remaining production-schema-compatible Stage2 tests pass with the candidate code against the production schema.

This verdict applies only to the fixed delivery SHA `1451d4dcd3f542f33e2cb4fb12225f5594a1132d`. Evidence and execution claims are assessed as submitted; no production operation or test suite was independently rerun by this review.

## R3 item disposition

### Candidate shadow / Stage2 compatibility — partially addressed; remains open

The new `evidence/prod_wiring_grayscale_candidate_shadow.txt` identifies:
- Candidate clean worktree HEAD: `766a598cc3c3027ad414552d191ba9decf5f680e`.
- Key candidate source fingerprints for api, models, coordinator, worker, registry, and task_state.
- Restored production DB backup fingerprint `ae74f9c6ef13847d5023d07e4719e278afa471766195b47eec859d3f36b0c266`, Alembic 005, Cue healthy/revision 6, and row counts.
- Candidate raw SQL and ORM reads against that restored production DB copy succeeded; the evidence states the copy was read-only.
- The full 27-test Stage2 matrix, including pg_bound, passed with EXIT=0 **on candidate schema**.

The report maps candidate migrations 006/007/008 and audit_outbox to candidate-only functionality outside the production 005 schema and outside this grayscale acceptance scope. This is a valid scope distinction, and the prior four production-code failures should not be mislabeled as passes.

However, the required pairing is candidate code against the production schema. The evidence demonstrates only a read probe for that pairing; the 27-test matrix is explicitly candidate code × candidate schema. The earlier 21-pass/4-fail run was production code × production schema, so it does not fill the missing candidate-code result either.

**Required closeout:** On an isolated restored copy of the production Alembic-005 schema, run the candidate-code Stage2 tests that are applicable without candidate-only migrations/features. Bind the exact test list, candidate source SHA, DB-copy identity/schema, read-only/isolation configuration, and per-test results. Explicitly map excluded tests to migrations/features 006/007/008/audit_outbox and keep them marked out of scope/N/A rather than passed. If a test requires writes, run it only against a disposable clone of the restored copy, never production. Alternatively, keep Step 2 and the overall grayscale result explicitly PARTIAL and do not claim Stage4 §5 step 2 complete.

### First-batch human confirmation — correctly dispositioned as not evidenced

The report states that no contemporaneous per-task confirmation artifact exists, that no retroactive confirmation was created, and that no new dispatch occurred. It limits Step 3 acceptance to the evidenced single-task dispatch and exactly-once reconciliation, without claiming the required first-batch human-confirmation control was met.

This is the correct evidence treatment. Do not dispatch another task to recreate the opportunity, and do not manufacture a retrospective approval. Step 3 is therefore **partially accepted only**, not full Stage4 §5 step-3 acceptance. The one-task cap remains consumed.

### Rollback limitation — correctly preserved

The rollback-point record retains the six container IDs, running image IDs, volume/mount identities, compose fingerprint, and DB-backup fingerprint. Rev4 continues to disclose that locally built API/worker images are host-local only, no off-host image export exists, and non-PostgreSQL volumes have no independent snapshots. This is a bounded host-local rollback record, not portable disaster recovery. The limitation is accurately preserved.

### Provider cursor-chain reconciliation — accepted for the submitted evidence

The previously submitted cursor-chain artifact remains part of the manifest. Its 13 pages are linked by matching input/previous-output cursor hashes, all pages are HTTP 200, the terminal page has no next cursor, and the 618 raw events deduplicate to 618. The task-bound work-order events remain exactly one user message and one assistant message. This review does not independently query the provider.

## Manifest and log binding

The manifest lists eight payloads, including the updated report and candidate-shadow evidence. The hashcheck transcript records all eight entries as `OK` and `EXIT=0`. The log-binding file associates the report/evidence hashes with the R4 run identifier, base commit `bcb898581b3a2089fbe1910cddd1531dcd777aa2`, and manifest digest `720912abb1ca8ff68be015e942574163c18f1aa38649e5d0a42322fd232a7039`.

These integrity results are supported by the submitted hashcheck and binding records; they are not an independent execution of `sha256sum` or verification against the production host. The Stage4 305-pass result remains a historical baseline, not an R4 rerun.

## Scope and operational boundary

- The owner's authorization remains limited to Cue single-account Stage4 §5 scope and its stated exclusions.
- The one-task dispatch limit has been consumed. No further dispatch, retry, credential handling, production write, deployment, other agent, or multi-account expansion is authorized by this review.
- The `adapter_unknown` first-poll/manual coordinator recovery observation remains unresolved and must remain visible.
- First-batch human confirmation is not evidenced; Step 3 acceptance is partial.
- The production-schema-compatible candidate Stage2 matrix remains unproven; Step 2 and the overall package remain PARTIAL until that evidence is supplied.
- L4/L5, Gateway E2E, other agents, and broad production readiness remain unaccepted.

## Required next evidence

1. Candidate-code Stage2 tests applicable to production Alembic-005 schema, executed against an isolated restored copy (or a disposable clone where writes are required), with exact test list, source/DB identity, isolation configuration, results, and explicit N/A mapping for candidate-only migrations/features.
2. Preserve the Step-3 human-confirmation control as not evidenced and the single-task limit as consumed; no new real task is to be dispatched.

No new production operation is requested or authorized by this review.
