# M2-1D-C — Manus/Cue Adapter Internal Integration

Status of evidence: **Mock-verified end-to-end inside AMOS**. No real
Manus API call was made in this phase; the earlier external connector
verification (2026-12-10) is referenced, not repeated. A real
AMOS-internal run remains pending explicit authorization and secure
injection of `MANUS_API_KEY` into the AMOS process environment.

## The formal call chain

```
API POST /tasks (or Coordinator.plan)
  -> Registry row for `cue` (adapter_type="rest", secret_ref, limits.adapter_config)
  -> TaskService.adapter_for("cue")            [default factory, key "manus"]
  -> ManusCueAdapter(config from registry, turn_store=DBTurnStore)
  -> TaskService.dispatch / poll / collect     [phased, fenced, idempotent]
  -> Coordinator.run / Worker.process_task     [lease-held driving loop]
  -> Coordinator.synthesize                    [provenance + strict verification states]
```

`adapter_type="rest"` (registry vocabulary) and the factory key
`"manus"` stay separate responsibilities; the factory translates.
Nothing in the chain is test-only: the E2E tests drive the default
factory with the registry row pointing `adapter_config.base_url` at a
local Mock Manus HTTP server.

## Persistent association (no in-memory source of truth)

| Link | Stored where |
|---|---|
| AMOS task → remote task | `tasks.provider_ref` (= the bound Cue Agent main task id) |
| AMOS task → dispatch | `dispatches` row (prepared/submitting/submitted/outcome_unknown/completed) |
| turn intent & attribution | `adapter_turns` via DBTurnStore (recorded BEFORE the HTTP request) |
| result | `tasks.result` (validated Result Envelope), written by fenced `collect()` |

Adapter instances are rebuilt per service call; recovery after a
rebuild or process restart needs only the database (proven by
`test_adapter_rebuild_recovers_association`).

## No lock held across the network

`poll`, `collect`, `cancel` and `continue_task` run their entry
fencing check, then END the transaction (`db.commit()`) before the
adapter's HTTP call, and re-validate fencing under a fresh row lock
when the call returns. `dispatch` already committed its claim before
submitting. Proven on real PostgreSQL by
`test_pg_no_row_lock_held_during_remote_call`: while worker A's poll
is blocked inside the remote call, another session can immediately
UPDATE the task row (lease expiry) — impossible if the row lock were
held — and A's post-call write is then rejected by fencing.

## Failure semantics (unchanged guarantees, now exercised end-to-end)

- At-most-once external submission; `outcome_unknown` never auto-retries.
- Remote `error` → task `failed`; remote stop without completion
  evidence → never `succeeded` (result stays unverified).
- A failed later write never overwrites a persisted result.
- Without a configured, evidence-verified registry entry, `cue` stays
  `unverified` and required-Cue plans block — health is never faked.

## R2 addendum — turn isolation & worker continuation

**Turn isolation.** Every turn row carries a stable `turn_id`
(the `adapter_turns` primary key). `record_intent` returns it; every
`mark` is addressed by `turn_id` (or by provider_ref + amos_task_id);
`latest(provider_ref, amos_task_id)` reads THIS task's turn. The
adapter instance serving a call knows its AMOS task (TaskService
passes it into the factory; `submit` also adopts it from the task
dict), so status classification, result collection and unverified-
reply preservation all read the current task's own turn window —
never the shared conversation's global latest turn.

**Shared-conversation serialization.** A Cue Agent's remote side is
one conversation; interleaved turns cannot be reliably attributed,
so submissions are serialized by a DB-persisted per-agent mutex
(`agent_conversation_locks`, migration 004): `submit` records its
intent, then acquires the lock. If another AMOS task's turn is
active, the submission provably does not start: the turn is marked
`deferred` and the adapter raises `ConversationBusyError`;
`TaskService.dispatch` restores the dispatch record to `prepared`,
leaves the task `queued`, and a later drive retries. The lock is
released when the holder's turn classifies terminal (or is
cancelled), and expires after 30 minutes so a crashed holder never
wedges the agent. Same-task continuation (`continue_task`) may
re-acquire its own conversation's lock.

**Worker continuation.** `process_task` still bounds one call to 3
poll rounds; continuation is the queue's job:
- InMemoryQueue: unfinished statuses (queued/dispatched/running/
  verifying) are `reschedule()`d with a backoff delay
  (`reschedule_delay`, default 0.5 s) — no hot loop, no polling storm.
- Redis Streams: `reschedule()` is a deliberate no-op — an un-acked
  entry stays pending and `claim_pending` redelivers it; that IS the
  mechanism, and no duplicate stream entry is ever added.
- Startup recovery (`requeue_dispatchable`) now also enqueues
  already-submitted active tasks (dispatched/running/verifying/
  unknown) when a DispatchRecord proves their submission state;
  recovery can only poll/collect them, never resubmit.
`worker.drive_queue()` runs this loop in bounded form (used by tests
and embedders); `main()` applies the same ack/reschedule handling.

**Migration 005** widens `adapter_turns.submitted_ms` to BigInteger:
millisecond epochs overflow PostgreSQL INTEGER — a latent defect the
R2 PostgreSQL turn test exposed on first real insert (SQLite's
flexible typing had hidden it).

## R2 FINALFIX addendum — lock lifecycle safety

The 30-minute lock TTL alone must never free a live conversation:

- **Renewal**: `get_status` renews the holder's lock after every poll
  that classifies the turn still active (running / waiting_user /
  waiting_external / unknown — `outcome_unknown` is NOT terminal and
  never releases). `renew_conversation_lock` matches agent + turn +
  task exactly and refuses to resurrect an expired lock.
- **Expiry ≠ termination**: `acquire_conversation_lock`, when facing
  an expired lock, checks the holder's AMOS task in the tasks table:
  while it is dispatched/running/verifying/unknown, the steal is
  refused and the conversation stays owned. Only a terminal, waiting
  or missing holder task frees the steal.
- **Recovery order**: the old task is recovered first (poll/collect
  via the worker/coordinator); its terminal classification releases
  the lock, and only then may a new task submit.
- **Old holders are powerless**: renew/release match the exact
  turn_id (and task), so a displaced holder can neither renew nor
  release the new holder's lock. Lock DB errors propagate —
  fail-closed — and no lock operation holds a DB row lock across a
  Manus HTTP request (renew/release happen after the response, in
  their own short transactions).

## R2 FINALFIX2 addendum — waiting-state holder protection

`waiting_user` and `waiting_external` are non-terminal: the holder
task can resume via `continue_task`, and workers safe-ACK such tasks
(so no poll-time renewal keeps their locks fresh). They are therefore
part of `ACTIVE_HOLDER_STATUSES`: an expired lock whose holder task
is waiting still cannot be stolen. The original task's `continue`
re-acquires its own conversation lock (expired + same task is a
takeover by the rightful owner, not a steal), and only the holder's
own terminal classification or cancel frees the conversation. A
long-waiting task never loses its conversation to an auto-release;
the new task keeps queue/wait semantics.
