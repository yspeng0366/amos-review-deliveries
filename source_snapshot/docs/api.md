# AMOS API Reference

Base: the FastAPI app (`app/api.py`). All business endpoints require
`Authorization: Bearer <ADMIN_BOOTSTRAP_TOKEN>`. `/health` and `/ready`
are public. Validation errors never echo submitted input (a rejected
secret_ref cannot leak back).

## Registry
- `POST /agents` (201) — register; new agents always start `unverified`.
- `GET /agents?status=` — list. `GET /agents/{id}` — fetch.
- `PATCH /agents/{id}` — update (adapter_type revalidated; `revoked` cannot be revived).
- `POST /agents/{id}/disable` · `POST /agents/{id}/revoke` · `POST /agents/{id}/status`
- `PUT /agents/{id}/capabilities` — replace capability set (verified external capabilities require an evidence URI).

## Adapters (M1 surface)
- Manual: `GET /adapters/manual/capabilities`, `POST /adapters/manual/submit`,
  `GET /adapters/manual/status/{ref}`, `POST|GET /adapters/manual/result/{ref}`,
  `POST /adapters/manual/cancel/{ref}` — handoffs persist in the DB.
- Mock: `POST /adapters/mock/submit`, `GET /adapters/mock/status/{ref}`,
  `GET /adapters/mock/result/{ref}`, `POST /adapters/mock/cancel/{ref}`.

## Tasks
- `POST /tasks` (201) — body: objective, title?, requester?, agent_id?,
  parent_task_id?, required_agents?, payload?, idempotency_key?.
  A repeated idempotency_key returns the original task.
- `GET /tasks?status=` · `GET /tasks/{id}` · `GET /tasks/{id}/events` · `GET /tasks/{id}/result`
- `POST /tasks/{id}/dispatch|poll|collect|cancel` — driven through the
  TaskService state machine under a lease; illegal transitions are
  rejected, never forced.
- `POST /tasks/{id}/continue` — body: `{"input": ...}` (a string message,
  or `{"type":"confirm_action","event_id":...,"input":{...}}` for a
  Manus confirmation).

Task statuses: draft, validating, planned, approval_required, queued,
dispatched, running, waiting_external, waiting_user, verifying,
succeeded, partial, failed, cancelled, timed_out, unknown.
`unknown` is the outcome_unknown landing state: recoverable via
poll/collect, never silently retried.

## Artifacts
- `POST /artifacts` (multipart file; task_id?, agent_id?) — bytes are
  hashed by AMOS; the artifact is `verified` with its real sha256/size.
- `POST /artifacts/discovered` — metadata-only registration; stays
  `discovered_unverified`, sha256 null, download returns 409.
- `GET /artifacts?task_id=` · `GET /artifacts/{id}/download` · `POST /artifacts/{id}/verify`
  (re-reads stored bytes; a mismatch demotes the artifact and errors).

## Coordinator
- `POST /coordinator/plan` — body: objective, required_agents?, requester?.
  Returns `{parent_task_id, status: planned|blocked, selected, children, problems}`.
  A required agent that is blocked/missing/not dispatchable blocks the
  plan (parent → approval_required); it is never substituted.
- `POST /coordinator/run/{parent_task_id}` — dispatches children,
  collects, and returns the synthesis (aggregate status + per-child
  provenance; unverified outcomes are never upgraded).
- `GET /coordinator/blocked` — the blocked-agent registry with reasons.

## Audit & admin
- `GET /audit?agent_id=` — latest audit rows (registrations, dispatch,
  collect, cancel, continue).
- `GET /admin` — functional admin page (token in sessionStorage; agents,
  blocked agents, plan/run, task actions, audit).
