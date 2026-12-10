# P0-C 方案固定 SHA 独立复审

- Review date: 2026-12-11
- Delivery repository: `yspeng0366/amos-review-deliveries`
- Proposal delivery SHA: `181bd715bb062737737b02b571a529b8d56df99a`
- Proposal file: `P0C_SCHEME.md`
- Verdict: **NEEDS REVISION — design direction accepted, implementation NOT AUTHORIZED**

## 1. Decision

The proposal is directionally consistent with the P0-B boundary and the V3.1 architecture: it keeps Muse as the execution principal, uses PostgreSQL as the source of truth, establishes leases with monotonic fencing, preserves owner/lease isolation, uses transactional audit outbox, and keeps production, Provider onboarding, R11, M2-1B, paid APIs, and CI claims outside this phase.

However, this revision is not ready for implementation authorization. The five requested decision points are adjudicated below, and several contract-level details must be incorporated into a revised scheme before coding. In particular, the proposed cancellation confirmation semantics conflict with the frozen release contract, deadline enforcement is incomplete if the periodic scanner is excluded, and capability filtering can starve compatible tasks if it is applied only after limiting the locked candidate set.

**Disposition: Muse may prepare P0-C Revision 2 incorporating this review. No P0-C code, migration 007, database upgrade, deployment, or production action is authorized by this review.**

## 2. Source material inspected

At fixed delivery SHA `181bd715bb062737737b02b571a529b8d56df99a`, inspected:

- `P0C_SCHEME.md`
- `AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md` — §§5.6–5.15, 6, 7, 8.1, 8.3, 9
- `P0_AUTHORIZATION_DESIGN.md` — §§3, 4, 6, 7, 8
- `P0_IMPLEMENTATION_PLAN.md` — P0-C scope and migration boundary
- `impl-snapshot/app/models.py` — Task and Artifact models
- `impl-snapshot/app/p0b_api.py` — task creation and payload task_type storage
- `impl-snapshot/app/principal_auth.py` — Muse scopes and principal authentication
- `impl-snapshot/migrations/versions/006_p0b_identity.py`

The inspected P0-B snapshot confirms that Task already has `lease_owner`, `lease_expires_at`, and `fencing_token`; migration 006 adds `execution_id`, `lease_id`, `claim_count`, `deadline_at`, and `cancel_requested`. It also confirms that task creation currently stores `task_type` in `payload["task_type"]`, rather than a dedicated column.

## 3. D1–D5 decisions

### D1 — P0-C scope split

**Decision: split delivery into P0-C1 and P0-C2 under the P0-C umbrella.**

- **P0-C1:** claim, ack, renew, progress, result, release, lease recovery/fencing, claim idempotency, and cancellation 202/confirmation integration.
- **P0-C2:** Muse Artifact upload endpoint and its seven-tuple authorization, content validation, storage/metadata consistency, and upload idempotency.

This split is for delivery size and reviewability only. It does not remove Artifact upload from the frozen P0-C endpoint scope. P0-C is not complete until both C1 and C2 independently pass fixed-SHA review. P0-B's existing ChatGPT Artifact read/download paths remain unchanged. No MinIO backend redesign is included.

### D2 — task_type storage

**Decision: add a dedicated nullable `tasks.task_type` column in migration 007 and index it. Do not use JSON extraction as the production claim selector.**

Required migration behavior:

1. Add the column nullable.
2. Backfill deterministically from `payload["task_type"]` for rows where the value is a valid non-empty string.
3. Leave missing, malformed, or ambiguous historical values NULL; do not invent a type and do not make such rows claimable.
4. Add the claim index, preferably `(status, task_type, created_at)`.
5. Do not add a blanket default such as empty string, and do not force NOT NULL until the data audit proves every row can satisfy it.
6. Verify the actual 006 baseline schema before migration; include up→down→up evidence on a disposable non-production PostgreSQL 16 database.

The JSON payload remains the original task input; the dedicated column is the indexed scheduling discriminator. This decision does not authorize production migration.

### D3 — deadline and lease expiry adjudication

**Decision: use both lazy adjudication and a periodic server-side scanner.**

- Claim-time lazy recovery must process expired leases before selecting new queued work.
- Task read paths must not continue presenting an overdue task as actively executable; they should invoke or reflect the same idempotent deadline adjudication logic.
- A periodic server-side scanner is required to enforce the frozen V3.1 §8.3 deadline contract: `deadline_at` is adjudicated to `timed_out` with scan interval **≤30 seconds**.
- The scanner and lazy path must share one transactional, idempotent adjudication function, use row locks/conditional updates, write task event and audit outbox atomically, and invalidate the lease/fencing so late writes are rejected.
- If the team chooses not to implement/run a scanner in this phase, it must explicitly propose a contract change; it may not claim compliance with the current ≤30-second deadline behavior.

The current proposal excludes resident scanner deployment while claiming both lazy and scanner recovery. Revision 2 must resolve that operational gap and include scanner execution/test evidence in P0-C1 acceptance.

### D4 — running cancellation confirmation

**Decision: add an explicit Muse cancellation-confirmation operation (for example, `POST /muse/v1/tasks/{id}/cancel-ack`) bound to the current lease.**

- `release` retains its frozen §5.12 meaning: release a valid lease and return the task to `queued`. It must not silently become a cancellation operation.
- A running task receiving ChatGPT cancellation remains `running` with `cancel_requested=true` and returns 202, as specified in §5.13.
- Muse confirms it has stopped through the dedicated cancellation-confirmation operation. In one transaction, the Hub transitions the task to `cancelled`, invalidates the lease, increments fencing, writes the event and audit outbox, and rejects subsequent stale writes.
- If the confirmation arrives after the task has already become terminal or the lease has been superseded, return the contract-defined conflict response; do not overwrite the terminal state.
- The timeout scanner may force `cancelled` after the defined cancellation grace period and lease expiry, using the same state-transition function.
- Do not overload Result Envelope `status`: §6 permits only `succeeded/partial/failed`; do not smuggle cancellation through `failed/error.code=cancelled` unless the frozen contract is formally revised.

Revision 2 must add the endpoint to the route/file/API matrix and define its request tuple, scope, response, replay behavior, error cases, and audit event.

### D5 — long polling

**Decision: accept database polling at 500ms intervals for this phase; do not require PostgreSQL LISTEN/NOTIFY or Redis notifications.**

Conditions:

- Each poll attempt uses a short independent transaction/session; never hold a row lock or open transaction while sleeping.
- Stop promptly on client disconnect or when `wait_seconds` expires (maximum 25 seconds).
- Empty result remains HTTP 200 with `tasks:[]`.
- Enforce per-principal concurrent long-poll limits and ensure the implementation does not exhaust the DB connection pool.
- Use bounded polling and avoid busy loops. Redis remains non-authoritative and is not required for correctness.

## 4. Additional blocking corrections required in Revision 2

### A. Capability filtering must not starve compatible work

The current design locks and limits rows by task type, then filters `required_agents`/capabilities in application code. If the first `max_tasks` locked rows are incompatible, the claim can return empty even while compatible tasks exist later in the queue.

Revise the candidate-selection algorithm so it scans a bounded ordered candidate window until it finds up to `max_tasks` compatible tasks, without dropping/locking incompatible tasks in a way that starves later claims. Keep selection and lease creation within the same transaction. Add a PostgreSQL test where early candidates are incompatible and a later candidate is compatible.

### B. Claim idempotency under concurrent duplicate requests

A unique constraint on `(principal_id, claim_request_id)` is necessary but not sufficient to describe the race behavior. Specify and test the losing concurrent request path:

- one transaction wins and commits the claim response;
- the losing transaction rolls back its attempted claim;
- it reads the winner's record, compares `request_digest`, and returns the exact stored response for same parameters;
- different parameters return 409;
- no task is double-claimed and no second lease is created.

The PostgreSQL test must use independent connections/processes, not only sequential replay.

### C. Execution tuple and frozen API schema alignment

P0 Authorization Design §3 requires checking the seven-part execution binding, including `execution_id`. The V3.1 request examples for ack/renew/progress/release explicitly carry `lease_id` and `fencing_token`, but do not all carry `execution_id`.

Revision 2 must state exactly how the server validates the current `execution_id` for each operation while preserving the frozen wire contract, or submit a separately identified contract/schema amendment for review. Do not silently claim the full seven-tuple is client-supplied where it is not.

### D. Define max_claims boundary precisely

State what happens when the fifth claim is released or expires without reaching a terminal result. The implementation must not allow an unintended sixth claim. Define the exact transactional point at which `claim_count >= max_claims` turns the task into `failed/max_claims_exceeded`, and test both explicit release and expiry after the fifth claim.

### E. Rate limit must work across API processes

The stated 60 claims/minute/principal limit cannot rely on a process-local in-memory counter in a multi-worker deployment. Specify a shared atomic enforcement mechanism and test it across independent processes. Keep Redis non-authoritative if it is used; a PostgreSQL-backed limiter is acceptable.

### F. Release replay semantics

The proposal says a repeated release by the same lease is idempotent after lease fields are cleared. Specify how the Hub proves that the replay refers to the previously released lease (for example, a persisted event/receipt keyed by task and lease ID), and ensure a stale or unrelated caller cannot obtain a false 200. Add replay and cross-lease tests.

### G. Cancellation and renew interaction

Define whether renew is allowed after `cancel_requested=true`. It must not permit an execution to extend the cancellation indefinitely. Specify the grace-period clock, lease behavior, and scanner transition so cancellation has a bounded completion path.

## 5. Required implementation boundary after scheme revision

The following remain excluded:

- Production VPS/DB/Redis/container/Caddy/firewall/DNS/credentials and production data.
- Provider onboarding (Cue, Doubao, Today, Hark), R11, M2-1B, P0-D/E/F.
- Paid API or plan changes.
- Changes to source_snapshot or original evidence.
- Any claim that PostgreSQL is fully covered or CI has passed; current statuses remain PG PARTIAL and CI BLOCKED unless new evidence changes them.

P0-C1/P0-C2 implementation, migration 007, and any non-production database upgrade remain **not authorized** until Revision 2 is submitted and receives a new explicit fixed-SHA approval. A design verdict is not implementation permission.

## 6. Final disposition

**Verdict: NEEDS REVISION.**

**D1:** split P0-C1 core protocol and P0-C2 Artifact upload; both required for P0-C completion.  
**D2:** dedicated nullable `task_type` column + deterministic backfill + index.  
**D3:** lazy adjudication plus a ≤30-second periodic scanner.  
**D4:** dedicated Muse cancellation-confirmation endpoint; preserve release semantics.  
**D5:** database polling at 500ms, with short transactions and connection limits.

Muse may submit P0-C Revision 2 incorporating the decisions and corrections above. **No implementation, migration, deployment, or production operation is authorized at this stage.**
