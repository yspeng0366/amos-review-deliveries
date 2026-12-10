# Muse Coordinator — Usage Guide

The coordinator (`app/coordinator.py`) is Muse's seat inside AMOS. It is
deliberately rule-based: AMOS itself contains no LLM. Muse (from
outside, via the API) supplies the judgement; the coordinator enforces
the invariants so no caller — human or model — can break them by
accident:

1. **Required agents are mandatory.** If the user names an agent that
   must participate, the plan includes it or the plan is blocked with
   the reason. Substitution is never silent.
2. **Blocked agents are never dispatched.** Today（国内版）, Hark and
   小豆 are recorded blocked (official product limits / terms — see
   agent-capability-matrix.md). They are excluded from automatic
   selection, and a plan requiring one stops at `approval_required`
   for a human decision instead of degrading into copy-paste work.
3. **Provenance survives synthesis.** The parent task's result keeps
   every child's task id, agent id, status and result. A child that
   ended `unknown` or unverified stays that way in the synthesis.

## Flow

```
POST /coordinator/plan {objective, required_agents?}
  → parent task (draft → validating → planned) + one child per agent
POST /coordinator/run/{parent_id}
  → parent advances planned → queued → dispatched → running
  → each child: lease → dispatch → poll → collect (state machine)
  → synthesis: all succeeded → succeeded; some → partial;
    any waiting → waiting_user; any unknown → unknown; else failed
```

Automatic selection (no required agents): dispatchable, non-blocked
agents first; real adapters before manual_handoff; manual handoff is a
legitimate T0 path and is labelled as such in the plan.

## Handling the waiting / unknown states

- `waiting_user` (AskUser): answer with `POST /tasks/{id}/continue`
  and a plain message input.
- `waiting_user` with `waiting_kind=confirm_action` (Manus): a plain
  message is NOT a confirmation. Continue with
  `{"type":"confirm_action","event_id":"<waiting_for_event_id>","input":{...}}`.
- `unknown` (outcome_unknown): the submission may have been delivered.
  Never resend blindly — `poll`/`collect` first to verify, then decide.
- Child failure: the synthesis reports it; re-planning with a different
  agent is a new plan, made explicitly by Muse, not an automatic swap
  of a user-required agent.

## Programmatic use

```python
from app.coordinator import Coordinator
coord = Coordinator(db_session)
plan = coord.plan("Research X and draft a summary", required_agents=["cue"])
result = coord.run(plan["parent_task_id"])
print(result["status"], result["synthesis"]["provenance"])
```

## M2-FINAL-R1 updates

- **Capability gate**: automatic dispatch requires a verified `submit`
  capability AND agent status `configured`/`healthy`. `unverified`,
  `degraded`, `disabled`, `revoked` agents are excluded with a recorded
  reason (`plan.excluded`). Manual handoff is never auto-selected; it
  is used only when explicitly required. A required agent that fails
  the gate blocks the plan — never substituted.
- **Aggregation**: children still in flight (draft…verifying) aggregate
  to parent `running`, never `failed`. Partial success requires all
  children terminal with at least one success.
- **Re-entry**: `run()` is idempotent — children are never re-created,
  and the persistent dispatch record makes re-dispatch a no-op.
- **Queue wiring**: planned children and API-created tasks are enqueued
  (DB committed first; on queue failure the task persists and the
  worker requeues dispatchable tasks at startup).

## M2-FINAL-R1.1 updates

- **Verification states**: each child result is classified as
  `verified` (envelope evidence item kind="verification",
  reference "passed:<method>"), `failed_verification`
  ("failed:<method>"), `unverified` (result present, no such
  evidence), or `not_available` (no result). Artifact hashes attest
  byte integrity only — never content correctness. The parent's
  `verification.all_verified` is true only when EVERY child is
  verified. The legacy boolean `verified_result` is kept for
  compatibility; its derivation was corrected in R1.1 to mean
  "explicit verification evidence exists" (previously it meant
  "a result exists" — that was the bug).

## R1.1 final-fix addendum

Verification evidence grammar is now strict: the reference must be
exactly `passed:<method>` or `failed:<method>` with method matching
`[a-z0-9][a-z0-9._-]{0,63}`. Loose prefixes ("passedAnything",
"passed-malformed", empty or malformed methods, non-string
references) do NOT verify a result.
