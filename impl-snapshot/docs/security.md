# Security & Credential Management

## Credentials — references only
- The registry stores `secret_ref` and nothing else. Accepted forms
  (enforced by `app/secret_ref.py` in the Pydantic schemas AND the
  Registry service): `env:ENVIRONMENT_VARIABLE_NAME` or `vault://<path>`,
  or null. Anything else is rejected with an error that never echoes the
  submitted value; the API's 422 handler strips `input`/`ctx` so a
  rejected plaintext credential cannot leak back in a response.
- `vault://` has **no resolver** in AMOS. Adapters raise an explicit
  "not implemented" error rather than faking support.
- The Manus adapter resolves `env:NAME` from its own process environment
  at request time and places the value only in the `x-manus-api-key`
  header. It is never logged, never put in a URL, never included in
  exceptions, and redirects are never followed.
- Real key values live in the deployment environment / secret manager
  (e.g. the compose `.env`, chmod 600, never committed). AMOS databases,
  task payloads, envelopes, audit rows and reports contain references
  only.

## API authentication
- Every business endpoint requires the admin bearer token
  (`ADMIN_BOOTSTRAP_TOKEN` from the environment, compared with
  `secrets.compare_digest`). Missing/wrong token → 401. Token unset or
  left at the placeholder → the API fails closed with 503.
- `/health` and `/ready` are the only public endpoints.

## Untrusted external output
- Agent output is data, never instructions. Result Envelopes are
  validated against `schemas/result-envelope.schema.json` (strict
  RFC 3339 timestamps) before being stored; invalid envelopes are
  rejected, not repaired into success.
- Adapter response filtering: Manus message attachments are reduced to
  filename + content type (signed URLs dropped); artifact URLs are
  stripped of their query string (signature) everywhere; Agent persona
  text is never returned by discovery.
- Artifacts are `verified` only when AMOS itself hashed the bytes.
  Metadata-only discoveries stay `discovered_unverified` forever until
  bytes are ingested; a failed re-verification demotes the record.

## Concurrency & integrity
- Task writes go through leases with fencing tokens: a worker whose
  lease was taken over gets `StaleFencing` and cannot write.
- Idempotency keys make duplicate task creation return the original
  task instead of a second dispatch.
- outcome_unknown is a first-class state: possibly-delivered work is
  verified via status/result reads, never blindly resent.

## Terms & access control
- No integration bypasses a product's terms, login, captcha, paywall or
  rate limits. Hark's terms prohibit unauthorized automation; AMOS
  records it blocked rather than working around it. Rate limits (429)
  surface as typed errors with Retry-After; the adapter does not retry
  submissions automatically.

## M2-FINAL-R1 updates

- **Fencing integrity**: while a lease exists, EVERY state/result/
  artifact write must present the matching owner + fencing token;
  missing credentials do not bypass a lease. An expired lease rejects
  all writers including its old owner — re-acquisition is required.
  Lease acquisition takes a row lock where the dialect supports it.
- **Dispatch idempotency**: the `dispatches` table is the persistent
  guard; one AMOS task = at most one external submit. `outcome_unknown`
  is never auto-retried.
- **Turn persistence**: Manus/Cue submission intents are recorded in
  `adapter_turns` BEFORE the external request is sent; timeouts and
  5xx leave an `outcome_unknown` turn record for later verification.

## M2-FINAL-R1.1 updates

- **Crash-safe dispatch**: intent (`prepared`) and claim (`submitting`)
  are each committed BEFORE the external call; a crash leaves a durable
  record that recovery converts to `outcome_unknown` — never a resend.
  At-most-once submission; no exactly-once claim.
- **Fencing on every write path**: `transition()` and `note_event()`
  are fencing-checked against freshly-read lease state (lease fields
  are re-read from the DB, never trusted from a stale ORM object).
  After every external call, the worker revalidates fencing before
  writing results. Rejected writes are audited (`fencing_rejected`)
  without touching task state.
- **Verification semantics**: `verified_result` is true only with
  explicit verification evidence in the result envelope; see
  coordinator-guide.

## R1.1 final-fix addendum

Fencing checks now lock the task row (`SELECT ... FOR UPDATE` on
PostgreSQL) and read only the lease columns inside the writer's own
transaction — check and write are atomic, and any lock/read failure
rejects the write (fail-closed; the earlier refresh-based check and
its swallowed exceptions are gone, along with a set of duplicated
method definitions found during this fix — the live code is now the
only copy). Entry-point rejections in dispatch/poll/collect/cancel/
continue_task are audited (`fencing_rejected`) just like
transition/note_event rejections.
