"""Task service — persistence, lifecycle, leases/fencing, adapter dispatch.

PostgreSQL (via SQLAlchemy) is the source of truth. Every state change is
validated against app.task_state, recorded as a TaskEvent, and mirrored
into the audit log. Adapter outcomes are mapped, never trusted blindly:
an envelope is stored only after schema validation, and outcome_unknown
lands the task in `unknown` (recoverable), never in failed/running.
"""
import time
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from .models import Task, TaskEvent, AuditLog, Agent, DispatchRecord, new_id
from .task_state import assert_transition, is_terminal, IllegalTransition
from .validation import validate_result_envelope
from .adapters.base import ConversationBusyError

WAITING_RECOVERY_CAP = 30
"""Durable cap on poll-only recovery attempts for a waiting_user task
whose submission is proven by a submitted DispatchRecord. Attempts are
counted from persisted TaskEvents, so the cap survives worker restart."""

class TaskNotFound(Exception):
    pass

class StaleFencing(Exception):
    """A worker tried to write with an outdated lease/fencing token."""

class TaskService:
    def __init__(self, db: Session, adapter_factory=None):
        self.db = db
        self._adapter_factory = adapter_factory

    # -- adapter resolution --------------------------------------------------
    def adapter_for(self, agent_id: str, amos_task_id: str | None = None):
        if self._adapter_factory is not None:
            return self._adapter_factory(agent_id)
        from .adapters import ADAPTERS
        from .db import SessionLocal
        from .handoff_store import DBHandoffStore
        agent = self.db.get(Agent, agent_id)
        if agent is None:
            raise TaskNotFound(f"agent not found: {agent_id}")
        cls = ADAPTERS.get(agent.adapter_type if agent.adapter_type != "rest" else "manus")
        if agent.adapter_type == "manual_handoff":
            from .adapters import ManualHandoffAdapter
            return ManualHandoffAdapter(agent_id, store=DBHandoffStore(SessionLocal))
        if cls is None:
            raise TaskNotFound(f"no adapter registered for agent {agent_id} ({agent.adapter_type})")
        config = dict((agent.limits or {}).get("adapter_config") or {})
        if agent.secret_ref:
            config["secret_ref"] = agent.secret_ref
        if agent.adapter_type == "rest":
            # Production path: turn context is DB-persisted so adapter
            # instance rebuilds (every service call builds a fresh
            # adapter) never lose submission attribution.
            from .turn_store import DBTurnStore
            return cls(agent_id, config=config, turn_store=DBTurnStore(SessionLocal),
                       amos_task_id=amos_task_id)
        return cls(agent_id, config=config)

    # -- CRUD -----------------------------------------------------------------
    def create(self, objective: str, title: str = "", requester: str = "user",
               agent_id: str | None = None, payload: dict | None = None,
               idempotency_key: str | None = None, parent_task_id: str | None = None,
               required_agents: list | None = None, plan: dict | None = None) -> Task:
        if idempotency_key:
            existing = self.db.query(Task).filter_by(idempotency_key=idempotency_key).first()
            if existing is not None:
                return existing  # duplicate submission returns the original task
        task = Task(task_id=new_id(), objective=objective, title=title or objective[:80],
                    requester=requester, agent_id=agent_id, payload=payload or {},
                    idempotency_key=idempotency_key, parent_task_id=parent_task_id,
                    required_agents=required_agents or [], plan=plan or {}, status="draft")
        self.db.add(task)
        self.db.flush()
        self._event(task, "created", {"agent_id": agent_id, "idempotency_key": idempotency_key})
        self.db.commit()
        return task

    def get(self, task_id: str) -> Task:
        task = self.db.get(Task, task_id)
        if task is None:
            raise TaskNotFound(task_id)
        return task

    def children(self, parent_task_id: str) -> list[Task]:
        return self.db.query(Task).filter_by(parent_task_id=parent_task_id).order_by(Task.created_at).all()

    def events(self, task_id: str) -> list[TaskEvent]:
        return self.db.query(TaskEvent).filter_by(task_id=task_id).order_by(TaskEvent.created_at).all()

    # -- lifecycle --------------------------------------------------------------
    def _event(self, task: Task, event_type: str, detail: dict | None = None):
        self.db.add(TaskEvent(task_id=task.task_id, event_type=event_type, detail=detail or {}))

    def _audit(self, action: str, task: Task, detail: dict | None = None, actor: str = "system"):
        self.db.add(AuditLog(actor=actor, action=action, agent_id=task.agent_id, detail=detail or {}))

    def _reject(self, task_id: str, op: str, owner: str | None, exc: Exception):
        """Audit a fencing-rejected write WITHOUT touching task state,
        then re-raise. The audit row is committed on its own."""
        try:
            self.db.rollback()
            self.db.add(AuditLog(actor=owner or "unknown", action="fencing_rejected",
                                 detail={"task_id": task_id, "op": op}))
            self.db.commit()
        except Exception:
            try:
                self.db.rollback()
            except Exception:
                pass
        raise exc

    def _revalidate(self, task_id: str, owner: str | None, fencing_token: int | None) -> Task:
        """Re-check fencing against fresh DB state AFTER an external
        call returns, before any of its results are written (R1.1 fix 2)."""
        task = self.get(task_id)
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task_id, "revalidate", owner, e)
        return task

    def transition(self, task: Task, target: str, event_type: str = "transition",
                   detail: dict | None = None, actor: str = "system",
                   owner: str | None = None, fencing_token: int | None = None) -> Task:
        # Every state write is fencing-checked against fresh DB state.
        # Callers holding a lease MUST pass their credentials; a leased
        # task rejects credential-less writes (no default-arg bypass).
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task.task_id, f"transition:{target}", owner, e)
        assert_transition(task.status, target)
        previous = task.status
        task.status = target
        if is_terminal(target) and task.completed_at is None:
            task.completed_at = datetime.now(timezone.utc)
        self._event(task, event_type, {"from": previous, "to": target, **(detail or {})})
        self.db.commit()
        return task

    # -- lease & fencing -----------------------------------------------------------
    def acquire_lease(self, task_id: str, owner: str, ttl_seconds: int = 300) -> int:
        task = (self.db.query(Task).filter_by(task_id=task_id)
                .with_for_update().first())
        if task is None:
            raise TaskNotFound(task_id)
        now = datetime.now(timezone.utc)
        expires = task.lease_expires_at
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)  # SQLite returns naive; stored values are UTC
        if task.lease_owner and task.lease_owner != owner and expires and expires > now:
            raise StaleFencing(f"task {task_id} is leased by {task.lease_owner}")
        # Atomic CAS claim (Rev3): the conditional UPDATE only lands
        # when the lease is still free, ours, or expired at write
        # time. On PostgreSQL the FOR UPDATE read above already
        # serializes claimants; the CAS makes the same guarantee hold
        # where row locks are advisory (SQLite) and closes the
        # read-check-write window under competing workers.
        from sqlalchemy import or_, update
        # SQLite stores naive UTC; PostgreSQL timestamptz needs aware.
        cutoff = (now.replace(tzinfo=None)
                  if self.db.bind.dialect.name == "sqlite" else now)
        result = self.db.execute(
            update(Task)
            .where(Task.task_id == task_id)
            .where(or_(Task.lease_owner.is_(None),
                       Task.lease_owner == owner,
                       Task.lease_expires_at.is_(None),
                       Task.lease_expires_at <= cutoff))
            .values(lease_owner=owner,
                    lease_expires_at=now + timedelta(seconds=ttl_seconds),
                    fencing_token=Task.fencing_token + 1)
            .execution_options(synchronize_session=False))
        if result.rowcount != 1:
            self.db.rollback()
            raise StaleFencing(f"task {task_id} lease claim lost to a competing worker")
        self.db.expire(task)
        self._event(task, "lease_acquired", {"owner": owner, "fencing_token": task.fencing_token})
        self.db.commit()
        return task.fencing_token

    def release_lease(self, task_id: str, owner: str, fencing_token: int) -> None:
        task = self.get(task_id)
        self.assert_fencing(task, owner, fencing_token)
        task.lease_owner = None
        task.lease_expires_at = None
        self._event(task, "lease_released", {"owner": owner})
        self.db.commit()

    def _locked_lease(self, task_id: str):
        """Lock the task row (SELECT ... FOR UPDATE on PostgreSQL) and
        read ONLY its lease columns, inside the caller's current
        transaction. Reading just the lease columns is deliberate: a
        full populate_existing() refresh would clobber the caller's
        uncommitted business fields mid-flow.

        FAIL-CLOSED (R1.1 final fix 1): any database error while
        locking/reading raises StaleFencing. Nothing is swallowed:
        an unverifiable lease state means NO write."""
        try:
            row = (self.db.query(Task.lease_owner, Task.fencing_token,
                                 Task.lease_expires_at)
                   .filter(Task.task_id == task_id)
                   .with_for_update()
                   .one())
            return row.lease_owner, row.fencing_token, row.lease_expires_at
        except StaleFencing:
            raise
        except Exception as e:  # noqa: BLE001 - converted to fail-closed
            raise StaleFencing(
                f"fencing check could not lock/read task {task_id}: "
                f"{type(e).__name__}") from e

    def assert_fencing(self, task: Task, owner: str | None, fencing_token: int | None) -> None:
        """Fencing integrity (M2-FINAL-R1 issue 3; atomicity hardened in
        the R1.1 final fix).

        The task row is locked (FOR UPDATE) and its lease state re-read
        inside the caller's CURRENT transaction; the caller's write and
        commit happen in that same transaction with the lock held, so
        on PostgreSQL check-and-write is atomic against other workers.
        After an external call, callers re-run this via _revalidate(),
        which locks and re-reads again rather than trusting the
        previously loaded ORM object.

        - No lease held anywhere: unleased single-process writes allowed.
        - A lease EXISTS: every writer must present the matching owner
          and fencing token. Missing credentials do NOT bypass a lease.
        - An EXPIRED lease rejects everyone, including its old owner:
          the task must be re-claimed (acquire_lease) before any write.
        - Lock/read failures raise StaleFencing (fail-closed).
        """
        lease_owner, lease_token, expires = self._locked_lease(task.task_id)
        # keep the caller's object in sync on the lease fields only
        task.lease_owner, task.fencing_token, task.lease_expires_at = (
            lease_owner, lease_token, expires)
        if lease_owner is None:
            return
        if expires is not None:
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= datetime.now(timezone.utc):
                raise StaleFencing("lease expired; task must be re-claimed before writing")
        if owner != lease_owner or fencing_token != lease_token:
            raise StaleFencing("writer does not hold the current lease/fencing token")

    def note_event(self, task_id: str, event_type: str, detail: dict | None = None,
                   owner: str | None = None, fencing_token: int | None = None) -> None:
        task = self.get(task_id)
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task_id, f"note_event:{event_type}", owner, e)
        self._event(task, event_type, detail or {})
        self.db.commit()

    # -- adapter operations -----------------------------------------------------------
    def _envelope_for(self, task: Task) -> dict:
        return {"task_id": task.task_id, "agent_id": task.agent_id,
                "objective": task.objective, **(task.payload or {})}

    def dispatch(self, task_id: str, owner: str | None = None, fencing_token: int | None = None) -> Task:
        """Crash-safe dispatch (R1.1 fix 1).

        Phase 1: the dispatch INTENT (DispatchRecord, status=prepared)
        is committed in its own transaction BEFORE any external call.
        Phase 2: an atomic CAS claims prepared -> submitting and commits.
        Phase 3: Adapter.submit — the only point of external effect.
        Phase 4: fencing is revalidated, then the outcome is persisted.

        A crash after phase 3 leaves a durable "submitting" record;
        recovery converts it to outcome_unknown and NEVER resubmits.
        This is at-most-once submission — not distributed exactly-once,
        which the external platform does not offer.
        """
        task = self.get(task_id)
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task_id, "dispatch:entry", owner, e)
        if task.agent_id is None:
            raise IllegalTransition("parent/coordinator tasks are not dispatched directly")
        creds = {"owner": owner, "fencing_token": fencing_token}
        record = self.db.get(DispatchRecord, task_id)
        if record is not None:
            st = record.submit_status
            if st == "submitting":
                record.submit_status = "outcome_unknown"
                self._event(task, "dispatch_recovered_unknown", {"previous": "submitting"})
                if not is_terminal(task.status) and task.status not in ("unknown",):
                    for step in ("dispatched", "unknown"):
                        if task.status in ("queued", "running", "waiting_user", "waiting_external") or step == "unknown":
                            try:
                                self.transition(task, step, "outcome_unknown", **creds)
                            except IllegalTransition:
                                pass
                            if task.status == "unknown":
                                break
                self.db.commit()
                return task
            if st == "failed":
                # Explicit evidence the request never took effect
                # (rejected before acceptance): re-dispatch is allowed.
                record.submit_status = "prepared"
                self.db.commit()
            elif st != "prepared":  # submitted | outcome_unknown | completed
                self._event(task, "dispatch_deduped",
                            {"submit_status": st, "provider_ref": record.provider_ref})
                self.db.commit()
                return task
        if record is None:
            if task.status in ("draft", "planned", "approval_required"):
                self.transition(task, "queued", "queued", **creds)
            elif task.status != "queued":
                return task
            record = DispatchRecord(task_id=task_id, agent_id=task.agent_id,
                                    submit_status="prepared")
            self.db.add(record)
            try:
                self.db.commit()  # PHASE 1: intent durable before any external call
            except IntegrityError:
                self.db.rollback()
                return self.get(task_id)  # a concurrent worker won the intent
        # PHASE 2: atomic claim — exactly one submitter proceeds
        n = (self.db.query(DispatchRecord)
             .filter_by(task_id=task_id, submit_status="prepared")
             .update({"submit_status": "submitting"}, synchronize_session=False))
        self.db.commit()
        if n == 0:
            return self.get(task_id)
        self.db.refresh(record)
        # PHASE 3: external call
        adapter = self.adapter_for(task.agent_id, task.task_id)
        try:
            result = adapter.submit(self._envelope_for(task))
        except ConversationBusyError:
            # The external conversation is busy with another task's
            # turn; the submission PROVABLY did not start. Restore the
            # intent to "prepared" and leave the task queued — a later
            # drive (worker reschedule / coordinator re-entry) retries
            # safely. This is NOT outcome_unknown: nothing was sent.
            record.submit_status = "prepared"
            self._event(task, "dispatch_deferred_conversation_busy",
                        {"agent_id": task.agent_id})
            self.db.commit()
            return self.get(task_id)
        except Exception as e:
            http = getattr(e, "http_status", None)
            record.submit_status = "failed" if (http is not None and http < 500) else "outcome_unknown"
            try:
                self.db.commit()
            except Exception:
                self.db.rollback()
            raise
        # PHASE 4: revalidate fencing before writing the outcome
        task = self._revalidate(task_id, owner, fencing_token)
        record.provider_ref = result.provider_ref
        record.submit_status = {"running": "submitted", "waiting_user": "submitted",
                                "waiting_external": "submitted",
                                "outcome_unknown": "outcome_unknown",
                                "failed": "failed"}.get(result.status, "outcome_unknown")
        task.provider_ref = result.provider_ref
        self._event(task, "submitted", {"provider_ref": result.provider_ref,
                                        "submit_status": result.status,
                                        "detail": result.detail or {}})
        self._audit("task.dispatch", task, {"provider_ref": result.provider_ref, "submit_status": result.status})
        if result.status == "running":
            self.transition(task, "dispatched", "dispatched", **creds)
            self.transition(task, "running", "running", **creds)
        elif result.status == "waiting_user":
            self.transition(task, "dispatched", "dispatched", **creds)
            self.transition(task, "waiting_user", "waiting_user", **creds)
        elif result.status == "waiting_external":
            self.transition(task, "dispatched", "dispatched", **creds)
            self.transition(task, "waiting_external", "waiting_external", **creds)
        elif result.status == "outcome_unknown":
            self.transition(task, "dispatched", "dispatched", **creds)
            task.error = {"kind": "outcome_unknown",
                          "note": "Submission outcome unconfirmed; verify via poll/collect before any resend.",
                          "detail": result.detail or {}}
            self.transition(task, "unknown", "outcome_unknown", **creds)
        elif result.status == "failed":
            task.error = {"kind": "submit_failed", "detail": result.detail or {}}
            self.transition(task, "failed", "submit_failed", **creds)
        else:  # defensive: an adapter returning an uncontracted status
            task.error = {"kind": "uncontracted_submit_status", "submit_status": result.status}
            self.transition(task, "unknown", "outcome_unknown", **creds)
        self.db.commit()
        return task

    # -- waiting_user poll-only recovery (Cue Rev2) ---------------------------
    def waiting_recovery_state(self, task_id: str) -> dict:
        """Eligibility + durable attempt count for poll-only recovery.
        Eligible ONLY when a persisted DispatchRecord proves submission
        (submit_status=submitted, provider_ref present and matching the
        task). Prepared/submitting/failed/outcome_unknown records and
        missing/mismatched provider refs never activate recovery."""
        task = self.get(task_id)
        record = self.db.get(DispatchRecord, task_id)
        attempts = (self.db.query(TaskEvent)
                    .filter_by(task_id=task_id, event_type="waiting_recovery_poll")
                    .count())
        eligible = bool(
            task.status == "waiting_user" and task.agent_id
            and record is not None and record.submit_status == "submitted"
            and record.provider_ref and task.provider_ref
            and record.provider_ref == task.provider_ref)
        return {"eligible": eligible, "attempts": attempts,
                "cap": WAITING_RECOVERY_CAP}

    def claim_waiting_recovery(self, task_id: str, owner: str | None = None,
                               fencing_token: int | None = None) -> int | None:
        """Atomically (under the caller's lease/fencing) record one
        recovery poll attempt. Returns the new attempt count, or None
        when ineligible or the durable cap is reached (genuine waiting
        is parked, never polled past the cap, never resubmitted)."""
        task = self.get(task_id)
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task_id, "waiting_recovery:entry", owner, e)
        state = self.waiting_recovery_state(task_id)
        if not state["eligible"] or state["attempts"] >= state["cap"]:
            self.db.commit()
            return None
        self._event(task, "waiting_recovery_poll",
                    {"attempt": state["attempts"] + 1, "cap": state["cap"]})
        self.db.commit()
        return state["attempts"] + 1

    _STATUS_MAP = {"running": "running", "waiting_user": "waiting_user",
                   "waiting_external": "waiting_external", "failed": "failed",
                   "cancelled": "cancelled", "unknown": "unknown"}

    def poll(self, task_id: str, owner: str | None = None, fencing_token: int | None = None) -> Task:
        task = self.get(task_id)
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task_id, "poll:entry", owner, e)
        if task.provider_ref is None or task.agent_id is None:
            return task
        adapter = self.adapter_for(task.agent_id, task.task_id)
        self.db.commit()  # end the fencing transaction: no DB row lock is held during the remote call (M2-1D-C-3)
        st = adapter.get_status(task.provider_ref)
        task = self._revalidate(task_id, owner, fencing_token)  # lease may have moved during the call
        raw = st.get("status")
        self._event(task, "polled", {"adapter_status": raw, "manus_status": st.get("manus_status"),
                                     "stop_reason": st.get("stop_reason")})
        if raw == "succeeded":
            if task.status != "verifying":
                self.transition(task, "verifying", "adapter_succeeded", owner=owner, fencing_token=fencing_token)
        elif raw in self._STATUS_MAP:
            target = self._STATUS_MAP[raw]
            if target != task.status and not is_terminal(task.status):
                try:
                    self.transition(task, target, f"adapter_{raw}", {"adapter_status": st},
                                    owner=owner, fencing_token=fencing_token)
                except IllegalTransition:
                    self._event(task, "poll_ignored", {"adapter_status": raw,
                                                       "reason": f"no legal transition from {task.status}"})
                    self.db.commit()
        else:
            self._event(task, "poll_unrecognized", {"adapter_status": raw})
            self.db.commit()
        return task

    def collect(self, task_id: str, owner: str | None = None, fencing_token: int | None = None) -> Task:
        task = self.get(task_id)
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task_id, "collect:entry", owner, e)
        if task.provider_ref is None or task.agent_id is None:
            return task
        adapter = self.adapter_for(task.agent_id, task.task_id)
        self.db.commit()  # end the fencing transaction: no DB row lock is held during the remote call (M2-1D-C-3)
        res = adapter.collect_result(task.provider_ref)
        task = self._revalidate(task_id, owner, fencing_token)  # lease may have moved during the call
        if "protocol_version" in res:  # a Result Envelope — validate before storing
            validate_result_envelope(res)
            task.result = res
            self._event(task, "result_collected", {"envelope_status": res.get("status")})
            self._audit("task.collect", task, {"envelope_status": res.get("status")})
            target = {"succeeded": "succeeded", "partial": "partial", "failed": "failed",
                      "blocked": "waiting_user", "unknown": "unknown"}.get(res.get("status"), "unknown")
            if task.status == "verifying" or target in ("waiting_user", "unknown"):
                self.transition(task, target, "result_applied", owner=owner, fencing_token=fencing_token)
            if target in ("succeeded", "partial"):
                rec = self.db.get(DispatchRecord, task_id)
                if rec is not None:
                    rec.submit_status = "completed"
            self.db.commit()
            return task
        # Not an envelope: an adapter status dict — treat like a poll.
        self._event(task, "collect_no_envelope", {"adapter_status": res.get("status")})
        self.db.commit()
        return self.poll(task_id, owner, fencing_token)

    def cancel(self, task_id: str, owner: str | None = None, fencing_token: int | None = None) -> Task:
        task = self.get(task_id)
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task_id, "cancel:entry", owner, e)
        if is_terminal(task.status):
            return task
        if task.provider_ref and task.agent_id:
            adapter = self.adapter_for(task.agent_id, task.task_id)
            self.db.commit()  # end the fencing transaction before the remote call (M2-1D-C-3)
            out = adapter.cancel(task.provider_ref)
            task = self._revalidate(task_id, owner, fencing_token)
            self._event(task, "cancel_requested", {"adapter_status": out.get("status")})
            self._audit("task.cancel", task, {"adapter_status": out.get("status")})
            if out.get("status") == "cancelled":
                self.transition(task, "cancelled", "cancelled", owner=owner, fencing_token=fencing_token)
            else:  # adapter reports a different truth (e.g. already finished) — re-sync
                self.db.commit()
                return self.poll(task_id, owner, fencing_token)
            self.db.commit()
            return task
        self.transition(task, "cancelled", "cancelled", owner=owner, fencing_token=fencing_token)  # never dispatched: local cancel
        return task

    def continue_task(self, task_id: str, user_input, owner: str | None = None,
                      fencing_token: int | None = None) -> Task:
        task = self.get(task_id)
        try:
            self.assert_fencing(task, owner, fencing_token)
        except StaleFencing as e:
            self._reject(task_id, "continue_task:entry", owner, e)
        if task.provider_ref is None or task.agent_id is None:
            raise IllegalTransition("task has not been dispatched")
        adapter = self.adapter_for(task.agent_id, task.task_id)
        self.db.commit()  # end the fencing transaction before the remote call (M2-1D-C-3)
        out = adapter.continue_task(task.provider_ref, user_input)
        task = self._revalidate(task_id, owner, fencing_token)
        raw = out.get("status")
        self._event(task, "continued", {"adapter_status": raw})
        self._audit("task.continue", task, {"adapter_status": raw})
        if raw == "outcome_unknown":
            task.error = {"kind": "outcome_unknown", "note": "Continuation outcome unconfirmed; verify via poll."}
            self.transition(task, "unknown", "outcome_unknown", owner=owner, fencing_token=fencing_token)
        elif raw in self._STATUS_MAP and raw != task.status:
            try:
                self.transition(task, self._STATUS_MAP[raw], f"adapter_{raw}", owner=owner, fencing_token=fencing_token)
            except IllegalTransition:
                self.db.commit()
        else:
            self.db.commit()
        return task
