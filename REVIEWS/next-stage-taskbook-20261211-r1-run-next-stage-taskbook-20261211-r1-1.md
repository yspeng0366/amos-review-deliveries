task_id: next-stage-taskbook-20261211
delivery_sha: 81872858d914f988219f0b4f9c4b5f760bca6b7c
review_round: 1
run_id: run-next-stage-taskbook-20261211-r1-1
verdict: PASS
next_action: 按本任务书先完成证据基线与Mock离线阶段；任何Cue注入、生产接线或真实凭据工作另行取得用户明确授权。

# Review — next-stage-taskbook-20261211 r1

## Verdict

**PASS — taskbook issued, planning scope only.** The requested next-stage taskbook is supplied below and as `REVIEWS/NEXT_STAGE_TASKBOOK_20261211.md`. PASS means the plan is sufficiently bounded and has explicit stage gates; it does not certify every status assertion in the request, authorize execution against production, or expand existing permissions.

## Fixed-SHA review basis

Reviewed exactly `parallel/NEXT_STAGE_REQUEST_20261211.md` at delivery commit `81872858d914f988219f0b4f9c4b5f760bca6b7c`. The commit contains the requested scope, constraints, claimed completed work, and requested output. No moving-branch content was used as the review target.

## Evidence qualification

The request accurately preserves several previously reviewed limited-scope outcomes available in the review history: P1 diehao mechanisms Rev6 PASS (Mock/offline), P2 bounded orchestration Rev2 PASS (Mock/offline), Full Regression Rev3 PASS, and the Zero-cost E2E final5 PASS with its expressly bounded acceptance object. Those results remain limited to their stated artifacts and evidence; they do not establish production readiness.

The request also lists PG matrix/integration results, shared-backend dual-instance TCP results, Cue preflight results, CI alternative-path results, and vendor/platform assessments. Those claims are not independently revalidated by this single-file request artifact. Treat them as reported inputs requiring evidence reconciliation in Stage 0, not as newly granted acceptance or permission.

## Review findings

1. The request's non-production and zero-cost constraints are clear and internally consistent.
2. The explicit prohibition on treating this taskbook as authorization for Cue injection, production wiring, production deployment, or Manus Key injection is retained.
3. “Mock first” is made operational through ordered stages, measurable exit criteria, evidence requirements, and a stop/go gate.
4. The taskbook separates implementation correctness, isolated PostgreSQL/shared-backend verification, operational failure drills, and any later production decision. A PASS in an earlier stage cannot be carried forward as proof for a later stage.
5. No paid plan, paid API, paid hosting, paid automation, real account, production credential, or production mutation is required by this plan.

## Next-stage taskbook

### Mission and non-goals

Advance AMOS from the completed limited-scope P0/P1/P2 work into a reproducible, auditable, zero-cost **pre-production hardening lane**. Keep Muse as the execution/orchestration center and GPT as design/review/acceptance lead, consistent with the request.

Non-goals: production deployment or mutation; Cue injection; production wiring; Manus Key injection; real-account execution; paid plan/API/hosting/automation; opening experimental vendor-protocol lanes. These are excluded, not implied future permissions.

### Stage 0 — Evidence baseline and scope freeze (first; no code changes)

**Work**
- Build a claim-to-evidence ledger for every item in the request's “已 PASS 清单”.
- For each claim, record exact commit SHA, artifact paths, test command/output, environment/version, whether evidence is reported or independently reproduced, and the exact accepted scope.
- Reconcile the PG 16.2 matrix/integration results, shared-backend commit `8c20d61`, Cue preflight 130-pass result and injection-script review, CI alternative path, and platform/vendor assessments.
- Mark unavailable, stale, partial, or non-reproducible evidence as `UNVERIFIED`; do not infer PASS from a summary bullet.
- Freeze a clean baseline commit and record the working-tree state and dependency/runtime versions.

**Exit criteria**
- Every claim is either linked to immutable evidence or explicitly marked `UNVERIFIED`.
- Existing accepted scope and non-production boundaries are recorded without broadening them.
- No production credentials, real accounts, Cue injection, or production writes are used.
- A reviewer can reproduce the ledger from the cited commits and artifacts.

**Gate:** If the shared-backend or PG evidence cannot be tied to immutable artifacts, Stage 1 may proceed with the previously accepted Mock/offline baseline, but PG/shared-backend claims remain unaccepted.

### Stage 1 — Offline contract and integration hardening

**Work**
- Integrate the already-reviewed P1 deduplication/quota-aware selection and P2 bounded orchestration only through their existing interfaces; avoid unrelated refactors.
- Add contract tests for idempotency, context fingerprint changes, quota units, cooldown boundaries, terminal state transitions, deadline/cancellation races, reviewer identity binding, malformed findings, and failure isolation.
- Add deterministic fake-provider/session adapters and assert that test runs cannot make network calls or access real credentials.
- Add compatibility tests for persisted schema and explicit migration/rollback behavior in disposable test databases.

**Exit criteria**
- Targeted contract tests pass; full regression passes with all skips and exclusions explained.
- Negative tests demonstrate that malformed, stale, duplicate, over-quota, expired, and cancelled work fails closed.
- Tests prove no provider call is made after a terminal deadline/cancel decision unless execution had already atomically entered the running state under the accepted contract.
- No production configuration, credentials, or Cue path is introduced.

### Stage 2 — Isolated PostgreSQL and multi-instance verification

**Work**
- Use only disposable, isolated PostgreSQL test infrastructure and synthetic identities/data.
- Reproduce the claimed PG version matrix and integration chain; record exact image/version, schema/migration hashes, commands, logs, and teardown.
- Run two independent AMOS instances against the same isolated shared backend over real TCP; exercise concurrent session ownership, OAuth-state coordination using synthetic fixtures, rate-limit coordination, lease expiry, process restart, and duplicate submission.
- Include concurrent migration/startup tests and recovery from connection interruption.

**Exit criteria**
- All required PG tests pass from a clean environment and produce immutable, run-bound evidence.
- Two-instance tests demonstrate one authoritative shared state with no duplicate side effect, split-brain lease ownership, or lost committed update under the tested cases.
- Migration/startup concurrency and rollback behavior are explicitly tested.
- Test infrastructure is disposable and torn down; no production endpoint or real OAuth account is used.

### Stage 3 — Zero-cost operational failure drills

**Work**
- Run deterministic drills for runner restart, transient network loss/recovery, stale pointer replay, duplicate delivery, readback timeout, malformed receipt, and interrupted commit/readback.
- Verify the resident runner's pointer handling and committed readback using run-bound evidence, not a manually pasted pointer alone.
- Exercise retry/backoff and idempotency boundaries; preserve the original run identity and prevent retry from creating a second external side effect.
- Capture a manifest binding each log/export to the run ID, commit SHA, and artifact digest.

**Exit criteria**
- Each drill has an expected outcome, observed outcome, and machine-checkable evidence.
- Recovery is demonstrated without duplicate submission or silent loss.
- Readback confirms the exact committed result and identity fields.
- Any timeout, unavailable UI, or missing run-bound evidence is recorded as BLOCKED/NOT ACCEPTED, never inferred successful.

### Stage 4 — Consolidated pre-production acceptance and decision packet

**Work**
- Run the complete regression suite from the frozen candidate commit.
- Produce a concise acceptance matrix: requirement, evidence ref/hash, environment, result, limitations, and reviewer verdict.
- Produce a risk register and a rollback/recovery note for the non-production lane.
- List any remaining external dependencies and zero-cost alternatives.

**Exit criteria**
- All Stage 0–3 gates are either PASS with evidence or explicitly BLOCKED with an owner and next action.
- No unresolved P0/P1 correctness defect remains in the tested scope.
- A clean, immutable candidate SHA and evidence manifest are published.
- Final status is stated as **pre-production hardening accepted** only if all required gates pass; otherwise state the exact blocked stage. This status is not production authorization.

### Separate future authorization gate — excluded from this taskbook's execution

Cue injection, production wiring/deployment, Manus Key injection, real-account use, and production credentials require a separate explicit user decision and a separately scoped taskbook. No stage above may perform or prepare an irreversible production action. Until that separate authorization exists, keep Cue unverified and production integration out of scope.

## Review limitations

This is a planning-artifact review. I did not independently rerun the historical test suites or validate every additional PASS claim listed in the request. No production environment was accessed. The taskbook's gates explicitly require evidence reconciliation and fresh isolated verification where applicable.
