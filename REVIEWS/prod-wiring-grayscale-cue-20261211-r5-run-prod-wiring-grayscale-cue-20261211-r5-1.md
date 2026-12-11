task_id: prod-wiring-grayscale-cue-20261211
delivery_sha: 1c07c316b4635344855cea6771082456ebf51244
review_round: 5
run_id: run-prod-wiring-grayscale-cue-20261211-r5-1
verdict: PASS
next_action: Retain Stage4 §5 steps 2 and 3 and the overall grayscale as PARTIAL; do not dispatch again or treat this review as production-readiness approval.

# Review — bounded R5 evidence and status disclosure

## Verdict and scope

**PASS, limited to the bounded R5 submission and its explicit PARTIAL disposition.** The report now supplies the missing candidate-code × restored-production-schema evidence requested in R4 and accurately records the result as a compatibility limitation rather than claiming Stage4 §5 step 2 passed. The verdict accepts the integrity and candor of this bounded report; it does **not** convert the operational state to PASS, certify production readiness, or authorize further production activity.

## Fixed-SHA review

Reviewed exactly commit `1c07c316b4635344855cea6771082456ebf51244`:

- `parallel/PROD_WIRING_GRAYSCALE_REPORT.md`
- `evidence/MANIFEST_PROD_WIRING_GRAYSCALE.sha256`
- `evidence/prod_wiring_grayscale_hashcheck.txt`
- `evidence/prod_wiring_grayscale_log_binding.txt`
- Supporting evidence at the same SHA: `evidence/prod_wiring_grayscale_candidate_005.txt`, candidate shadow evidence, rollback-point evidence, and cursor-chain evidence.

## Findings

### 1. Candidate against restored production Alembic-005 clone

The new candidate evidence identifies candidate source HEAD `766a598cc3c3027ad414552d191ba9decf5f680e`, a disposable clone restored from the production backup, and an isolated PostgreSQL test database. The recorded schema version is 005 both before and after the run; the report says production was never connected. The fixture's schema-upgrade path was neutralized and its table truncation was confined to the clone.

The applicable integration subset reports **9 passed, 9 failed, 2 deselected**. The nine failures are recorded as PostgreSQL `UndefinedColumn` errors for candidate model/write-path columns absent from schema 005, including `owner_principal_id` and `created_by_principal_id`. This supports the bounded conclusion that candidate reads against the 005 copy were previously demonstrated, but the candidate write path is not compatible with the un-migrated 005 schema. Candidate deployment therefore requires its schema migrations before those write paths can work.

The report does not claim these nine failures passed. It maps candidate-only tests for migrations 006/007/008 and `audit_outbox` to N/A/out of scope for the production-005 matrix, rather than treating them as successful. The evidence demonstrates missing 006/007-era columns in the observed failures; the full candidate feature set still needs its applicable migration chain, including 008, before it can be treated as a candidate-schema deployment.

Accordingly, **Stage4 §5 step 2 remains PARTIAL**. This is the correct disposition. The test output is delivery-provided evidence; this review did not independently rerun the test suite or connect to production.

### 2. Step 1 — freeze and rollback evidence

The report retains the six-container snapshot, immutable running image identifiers, mounts, compose fingerprint, DB backup and patch-backup inventory. It also preserves the material limitations: API/worker images are host-local without off-host export, and non-PostgreSQL volumes do not have independent snapshots. The rollback record is useful and bounded; it is not represented as portable disaster recovery. Step 1 evidence remains accepted within that limitation.

### 3. Step 3 — single Cue task and confirmation boundary

The report retains the one-task record and exactly-once reconciliation evidence, including the provider cursor-chain record. It also continues to disclose that no contemporaneous per-task first-batch human confirmation artifact exists. That control remains **not evidenced**, and step 3 remains **PARTIAL**. This is the correct treatment; no retrospective confirmation is inferred and no second task should be dispatched to manufacture evidence.

The `adapter_unknown` first-poll/manual coordinator-run recovery observation also remains unresolved and is explicitly disclosed. It limits claims about normal unattended operation.

### 4. Manifest and binding

The manifest contains nine entries, including the updated report and new candidate-005 evidence. The supplied hashcheck records all nine entries as `OK` and `EXIT=0`. The log-binding file associates the evidence hashes with R5, base commit `f69f83e74ede6f53ccca95cea6dce356b222591f`, and manifest digest `1c9ceb7b98ee4b892e309bafbc136ae6218ab2091f829014cfd5e95b9148e255`. These checks are accepted as delivery-supplied integrity evidence, not as an independently repeated host-side hash run.

## Accepted status

- Stage4 §5 step 1: accepted within the documented host-local rollback limitations.
- Stage4 §5 step 2: **PARTIAL** — candidate reads on schema 005, but candidate write paths fail against missing 006/007 columns; migration-dependent candidate functionality is not accepted on 005.
- Stage4 §5 step 3: **PARTIAL** — one-task dispatch/reconciliation evidence is retained, but first-batch human confirmation is not evidenced; the task limit is already consumed.
- Overall Cue single-account grayscale: **PARTIAL**.

The prior scope boundary remains unchanged: Cue single-account only. No further dispatch, retry, credential handling, production write, deployment, other-agent activity, multi-account expansion, L4/L5 acceptance, Gateway E2E acceptance, or broad production-readiness claim is authorized by this review.

