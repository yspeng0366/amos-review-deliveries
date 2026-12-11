task_id: prod-wiring-grayscale-cue-20261211
delivery_sha: 88ccd4854d6e9705493a4e78d89b0994fabe85a2
review_round: 3
run_id: run-prod-wiring-grayscale-cue-20261211-r3-1
verdict: REVISE
next_action: Resolve the Stage4 §5 shadow-compatibility and first-batch human-confirmation gaps using existing evidence only; do not dispatch another task.

# Review — Prod Wiring Grayscale Cue R3

## Verdict

**REVISE.** The R2 evidence set has materially improved. R2-1 is substantially addressed at the container/image identity level, and R2-4 is addressed by a coherent, task-bound cursor-chain record. However, Stage4 §5 step 2 is not demonstrated as completed against the required new-code/production-DB-copy pairing, and step 3 still lacks auditable human confirmation of the exact first-batch task before dispatch. These are acceptance gaps, not an authorization-provenance blocker.

This review is limited to delivery commit `88ccd4854d6e9705493a4e78d89b0994fabe85a2` and the evidence reachable from that fixed SHA. Production actions and test runs are not independently repeated by this review.

## R2 item disposition

### R2-1 — Rollback point: substantially addressed, with a host-local limitation

`evidence/prod_wiring_grayscale_rollback_point.txt` records all six container IDs, immutable local image IDs, image references, mounts/volume identities, retained local images, compose-file fingerprint, and the DB-backup fingerprint. The retained image IDs match the running containers' image IDs. The report also identifies the six patch backup files and the isolated DB restore drill.

The remaining limitation is explicit and material: the locally built API/worker images have no off-host export, so rollback depends on those images remaining on this host. The compose/config is identified by fingerprint rather than included as a separately retained immutable snapshot, and the evidence records volume identities rather than independent snapshots of every non-PostgreSQL persistent volume. Accordingly, this is a useful rollback point record, but not proof of an off-host or full-volume disaster-recovery copy. Keep that limitation visible; do not describe rollback as independently portable.

### R2-2 — Shadow validation: not yet accepted

The shadow evidence reports a restored copy of the production DB (Alembic 005, 11 tables, Cue healthy/revision 6), 261 passed/1 skipped for the production test suite, and a Stage2 matrix result of 21 passed/4 failed.

The four matrix failures are reported as candidate-only migration/audit-outbox functionality absent from the production 005 schema. The raw output confirms failures in:
- `test_p0b_postgres.py::test_pg_ephemeral_business_and_migration`
- `test_p0c_postgres.py::test_pg_p0c_migration_and_scenarios`
- `test_p0c2_postgres.py::test_pg_p0c2_migration_and_scenarios`
- `test_pg12_crash_recovery.py::test_pg12_sigkill_before_commit_then_restart_delivers_once`

This is useful compatibility evidence, but it is not a passing Stage2 matrix. More importantly, Stage4 §5 step 2 calls for the **new candidate code** to be shadow-checked against a copy of the production DB. The evidence describes a production-code copy (only `app/api.py` is explicitly hash-matched to production) and reports candidate-only features failing against the production 005 schema. It therefore does not establish that the intended new-code/production-schema combination is compatible. The 261-pass result is a production-code regression result, not a substitute for that required candidate-code shadow check.

To close this item, provide a reproducible, read-only shadow result that identifies the exact candidate source revision and all relevant source fingerprints, the restored production DB identity/schema, and the complete Stage2 matrix outcome. Classify genuinely candidate-only tests as N/A only with explicit test-to-feature/migration mapping and a clear statement that those candidate features are not included in the accepted scope; do not relabel the four observed failures as a passing matrix. No production DB write or deployment is authorized by this review.

### R2-3 — First-batch human confirmation: still unresolved

The report now states the sequence honestly: the owner instruction at 23:16 CST, a pre-dispatch one-task limit brief, and the exact parent/child task identifiers. It also explicitly acknowledges that there is **no separate per-task human click/confirmation record**.

The owner instruction establishes the bounded project authorization, and the brief establishes that the one-task limit was communicated before the coordinator plan call. Neither, as evidenced here, records a human approval of the exact task content/identity immediately before its dispatch. R2 requested the actor, time, exact approved task, and limit as a contemporaneous confirmation event. The present record does not fully satisfy that criterion.

Do not attempt to repair this by dispatching another task or by creating a retroactive confirmation. The one-task cap remains consumed. If a contemporaneous approval artifact already exists outside this delivery, it may be added as evidence with its provenance; otherwise record this control as not evidenced and keep the Stage4 §5 step-3 acceptance limited accordingly.

### R2-4 — Provider cursor chain: addressed

The cursor-chain JSON contains 13 pages, all HTTP 200, totaling 618 events and 618 deduplicated events. The page message counts sum to 618; each page's input-cursor hash equals the preceding page's returned-cursor hash; the final page has `has_more=false` and no next cursor. The task-bound marker appears exactly twice: one user message and one assistant message, each with an event ID and content hash. No message bodies or URLs are included.

This closes the missing pagination/linkage evidence at the artifact level. The result remains delivery evidence; the provider operation is not independently replayed by this review.

## Manifest and binding review

The manifest contains seven payload entries: report, step12, step3, Stage4 regression baseline, rollback-point evidence, shadow evidence, and cursor-chain evidence. The hashcheck transcript records all seven as `OK` with `EXIT=0`. The log-binding file binds the report and evidence hashes to run `prod-wiring-grayscale-cue-20261211-r3`, base commit `d04da7dfe749a312ab62fb720b54a87ebf01f1af`, and the manifest hash.

The manifest/hashcheck/binding consistency is supported by the submitted records; the underlying production host and provider are not independently queried in this review. The Stage4 regression file remains a historical baseline (305 passed, 137 subtests passed), not a fresh R3 rerun.

## Scope and operational boundary

- The original owner authorization remains limited to Cue single-account Stage4 §5 steps and its stated exclusions.
- The single real-task dispatch limit is already consumed. This REVISE verdict does not authorize another dispatch, retry, credential operation, deployment, production write, other agent, or multi-account expansion.
- The `adapter_unknown` first-poll/manual coordinator recovery behavior remains an unresolved operational observation; it is not silently treated as fixed.
- L4/L5, Gateway E2E, other agents, and broad production readiness remain unaccepted.
- Any further review must use a new fixed delivery SHA and its complete manifest/evidence. It must not be used to expand the existing production authorization.

## Required next evidence

1. Complete the Stage4 §5 shadow-compatibility proof for the explicitly identified candidate source against the restored production DB copy, with honest classification of the four current matrix failures.
2. Supply a contemporaneous artifact proving the exact first-batch task was human-approved before dispatch, if one exists; otherwise preserve the step-3 confirmation gap as unresolved and do not dispatch again.
3. Preserve the documented host-local image-retention and volume-backup limitations in any rollback claim.

No new production task is requested or authorized by this review.
