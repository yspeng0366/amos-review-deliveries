"""Turn stores — where an adapter keeps per-turn submission context.

The Manus/Cue adapter records a submission INTENT (with its timestamp)
before it sends the HTTP request, then marks the delivery outcome.
Two implementations with identical semantics:
- DBTurnStore: production. Rows in `adapter_turns`; survives adapter
  rebuilds, API/worker process restarts, and is shared across processes.
- MemoryTurnStore: single-process tests only.

M2-1D-C R2 — turn isolation: every turn has a stable turn_id (the
AdapterTurn primary key). Marks and reads are addressed by turn_id or
by (provider_ref, amos_task_id) — NEVER by "the latest turn for the
provider_ref" alone, because several AMOS tasks share one Cue Agent
conversation. The stores also own the DB-persisted per-agent
conversation lock that serializes submissions on a shared conversation.
"""
import time
import uuid
from datetime import datetime, timedelta, timezone
from .models import AdapterTurn, AgentConversationLock, Task

# AMOS task statuses that keep an (even expired) conversation lock
# owned: the holder task is still working or its outcome is unknown,
# so its conversation must not be stolen (R2 FINALFIX).
ACTIVE_HOLDER_STATUSES = ("dispatched", "running", "verifying", "unknown",
                          "waiting_user", "waiting_external")
# waiting_user / waiting_external are NON-terminal: the holder task can
# resume via continue_task, and workers safe-ACK them (no poll-time
# renewal happens), so their expired locks must stay protected —
# expiry must never hand a resumable conversation to another task
# (R2 FINALFIX2). Long waits keep queue/wait semantics; the lock is
# freed only by the holder's own terminal classification or cancel.

def _now() -> datetime:
    return datetime.now(timezone.utc)

def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)

class MemoryTurnStore:
    def __init__(self, task_status_lookup=None):
        self._turns: dict[str, dict] = {}   # turn_id -> turn dict
        self._locks: dict[str, dict] = {}   # agent_id -> lock dict
        # Optional callable amos_task_id -> status|None, used by the
        # expired-lock guard (the DB store reads the tasks table
        # itself; the memory store has no task table).
        self._task_status_lookup = task_status_lookup

    # ----- turns ------------------------------------------------------
    def record_intent(self, agent_id: str, provider_ref: str, amos_task_id: str | None,
                      submitted_ms: int | None = None) -> dict:
        turn = {"turn_id": uuid.uuid4().hex, "agent_id": agent_id,
                "provider_ref": provider_ref, "amos_task_id": amos_task_id,
                "submitted_ms": submitted_ms if submitted_ms is not None else int(time.time() * 1000),
                "delivery_status": "intent", "detail": {}}
        self._turns[turn["turn_id"]] = turn
        return dict(turn)

    def mark(self, provider_ref: str, delivery_status: str, detail: dict | None = None,
             turn_id: str | None = None, amos_task_id: str | None = None) -> None:
        turn = self._resolve(provider_ref, turn_id, amos_task_id)
        if turn is not None:
            turn["delivery_status"] = delivery_status
            if detail:
                turn["detail"] = {**turn.get("detail", {}), **detail}

    def _resolve(self, provider_ref, turn_id, amos_task_id):
        if turn_id is not None:
            return self._turns.get(turn_id)
        if amos_task_id is not None:
            cands = [t for t in self._turns.values()
                     if t["provider_ref"] == provider_ref and t["amos_task_id"] == amos_task_id]
            return max(cands, key=lambda t: t["submitted_ms"]) if cands else None
        cands = [t for t in self._turns.values() if t["provider_ref"] == provider_ref]
        return max(cands, key=lambda t: t["submitted_ms"]) if cands else None

    def latest(self, provider_ref: str, amos_task_id: str | None = None) -> dict | None:
        turn = self._resolve(provider_ref, None, amos_task_id)
        return dict(turn) if turn else None

    # ----- conversation lock ------------------------------------------
    def acquire_conversation_lock(self, agent_id: str, turn_id: str,
                                  amos_task_id: str | None, ttl_seconds: int = 1800,
                                  previous_turn_id: str | None = None) -> bool:
        now = _now()
        held = self._locks.get(agent_id)
        if held is not None and _as_utc(held["expires_at"]) > now:
            if (held["turn_id"] == turn_id or held["turn_id"] == previous_turn_id
                    or (amos_task_id is not None and held["amos_task_id"] == amos_task_id)):
                held["expires_at"] = now + timedelta(seconds=ttl_seconds)
                return True  # same turn / same AMOS task continuing its conversation
            return False
        if held is not None and amos_task_id is not None and held["amos_task_id"] != amos_task_id:
            # Expired lock: expiry is NOT remote termination. If the
            # holder's AMOS task is still active, the conversation is
            # still owned — refuse the steal (FINALFIX guard).
            status = self._task_status_lookup(held["amos_task_id"]) if self._task_status_lookup else None
            if status in ACTIVE_HOLDER_STATUSES:
                return False
        self._locks[agent_id] = {"agent_id": agent_id, "turn_id": turn_id,
                                 "amos_task_id": amos_task_id, "acquired_at": now,
                                 "expires_at": now + timedelta(seconds=ttl_seconds)}
        return True

    def release_conversation_lock(self, agent_id: str, turn_id: str) -> None:
        held = self._locks.get(agent_id)
        if held is not None and held["turn_id"] == turn_id:
            del self._locks[agent_id]

    def renew_conversation_lock(self, agent_id: str, turn_id: str,
                                amos_task_id: str | None = None, ttl_seconds: int = 1800) -> bool:
        """Extend a LIVE lock held by exactly this turn/task. An expired
        lock is never resurrected by renewal; another holder's lock is
        never touched."""
        held = self._locks.get(agent_id)
        if held is None or held["turn_id"] != turn_id:
            return False
        if amos_task_id is not None and held["amos_task_id"] != amos_task_id:
            return False
        now = _now()
        if _as_utc(held["expires_at"]) <= now:
            return False  # expired: no resurrection
        held["expires_at"] = now + timedelta(seconds=ttl_seconds)
        return True

    def conversation_lock_holder(self, agent_id: str) -> dict | None:
        held = self._locks.get(agent_id)
        if held is None or _as_utc(held["expires_at"]) <= _now():
            return None
        return dict(held)

class DBTurnStore:
    """DB-backed turn store. Constructed with a session factory so each
    operation uses its own short-lived session (safe across processes)."""
    def __init__(self, session_factory):
        self._factory = session_factory

    # ----- turns ------------------------------------------------------
    def record_intent(self, agent_id: str, provider_ref: str, amos_task_id: str | None,
                      submitted_ms: int | None = None) -> dict:
        db = self._factory()
        try:
            row = AdapterTurn(agent_id=agent_id, provider_ref=provider_ref,
                              amos_task_id=amos_task_id,
                              submitted_ms=submitted_ms if submitted_ms is not None else int(time.time() * 1000),
                              delivery_status="intent", detail={})
            db.add(row)
            db.flush()
            turn = {"turn_id": row.id, "agent_id": row.agent_id, "provider_ref": row.provider_ref,
                    "amos_task_id": row.amos_task_id, "submitted_ms": row.submitted_ms,
                    "delivery_status": row.delivery_status, "detail": row.detail or {}}
            db.commit()
            return turn
        finally:
            db.close()

    def _resolve_row(self, db, provider_ref, turn_id, amos_task_id):
        if turn_id is not None:
            return db.get(AdapterTurn, turn_id)
        q = db.query(AdapterTurn).filter_by(provider_ref=provider_ref)
        if amos_task_id is not None:
            q = q.filter_by(amos_task_id=amos_task_id)
        return q.order_by(AdapterTurn.submitted_ms.desc()).first()

    def mark(self, provider_ref: str, delivery_status: str, detail: dict | None = None,
             turn_id: str | None = None, amos_task_id: str | None = None) -> None:
        db = self._factory()
        try:
            row = self._resolve_row(db, provider_ref, turn_id, amos_task_id)
            if row is not None:
                row.delivery_status = delivery_status
                if detail:
                    row.detail = {**(row.detail or {}), **detail}
                db.commit()
        finally:
            db.close()

    def latest(self, provider_ref: str, amos_task_id: str | None = None) -> dict | None:
        db = self._factory()
        try:
            row = self._resolve_row(db, provider_ref, None, amos_task_id)
            if row is None:
                return None
            return {"turn_id": row.id, "agent_id": row.agent_id, "provider_ref": row.provider_ref,
                    "amos_task_id": row.amos_task_id, "submitted_ms": row.submitted_ms,
                    "delivery_status": row.delivery_status, "detail": row.detail or {}}
        finally:
            db.close()

    # ----- conversation lock ------------------------------------------
    def acquire_conversation_lock(self, agent_id: str, turn_id: str,
                                  amos_task_id: str | None, ttl_seconds: int = 1800,
                                  previous_turn_id: str | None = None) -> bool:
        """Atomic acquire under a row lock: free, expired, own turn,
        same-instance continuation of its own prior turn, or
        same-AMOS-task continuation succeeds; another task's live turn
        refuses. The lock row is the mutex — no in-process state."""
        from sqlalchemy.exc import IntegrityError
        db = self._factory()
        try:
            for _attempt in range(3):
                now = _now()
                row = (db.query(AgentConversationLock).filter_by(agent_id=agent_id)
                       .with_for_update().first())
                if row is not None and _as_utc(row.expires_at) > now:
                    if (row.turn_id == turn_id or row.turn_id == previous_turn_id
                            or (amos_task_id is not None and row.amos_task_id == amos_task_id)):
                        row.expires_at = now + timedelta(seconds=ttl_seconds)
                        db.commit()
                        return True
                    db.rollback()
                    return False
                if row is None:
                    db.add(AgentConversationLock(agent_id=agent_id, turn_id=turn_id,
                                                 amos_task_id=amos_task_id, acquired_at=now,
                                                 expires_at=now + timedelta(seconds=ttl_seconds)))
                else:
                    # Expired lock. Expiry is NOT remote termination:
                    # if the holder's AMOS task is still active
                    # (dispatched/running/verifying/unknown), the
                    # conversation remains owned — the old task must be
                    # recovered via poll/collect first. Only a terminal,
                    # waiting or missing holder task frees the steal.
                    holder_task = db.get(Task, row.amos_task_id) if row.amos_task_id else None
                    if (holder_task is not None
                            and holder_task.status in ACTIVE_HOLDER_STATUSES
                            and row.amos_task_id != amos_task_id):
                        db.rollback()
                        return False
                    row.turn_id = turn_id
                    row.amos_task_id = amos_task_id
                    row.acquired_at = now
                    row.expires_at = now + timedelta(seconds=ttl_seconds)
                try:
                    db.commit()
                    return True
                except IntegrityError:
                    # A concurrent acquirer inserted the lock row first
                    # (the FOR UPDATE query saw no row to lock). Roll
                    # back and re-read: the next attempt judges the
                    # now-visible holder instead of crashing.
                    db.rollback()
                    continue
            return False
        finally:
            db.close()

    def release_conversation_lock(self, agent_id: str, turn_id: str) -> None:
        db = self._factory()
        try:
            row = db.get(AgentConversationLock, agent_id)
            if row is not None and row.turn_id == turn_id:
                db.delete(row)
                db.commit()
        finally:
            db.close()

    def renew_conversation_lock(self, agent_id: str, turn_id: str,
                                amos_task_id: str | None = None, ttl_seconds: int = 1800) -> bool:
        """Atomically extend a LIVE lock held by exactly this turn (and
        task, when given). Expired locks are NOT resurrected — renewal
        after expiry returns False and leaves the row untouched; the
        acquire-side active-holder guard is what still protects the
        conversation then. DB errors propagate (fail-closed)."""
        db = self._factory()
        try:
            now = _now()
            row = (db.query(AgentConversationLock).filter_by(agent_id=agent_id)
                   .with_for_update().first())
            if row is None or row.turn_id != turn_id:
                db.rollback()
                return False
            if amos_task_id is not None and row.amos_task_id != amos_task_id:
                db.rollback()
                return False
            if _as_utc(row.expires_at) <= now:
                db.rollback()
                return False  # expired: no resurrection
            row.expires_at = now + timedelta(seconds=ttl_seconds)
            db.commit()
            return True
        finally:
            db.close()

    def conversation_lock_holder(self, agent_id: str) -> dict | None:
        db = self._factory()
        try:
            row = db.get(AgentConversationLock, agent_id)
            if row is None or _as_utc(row.expires_at) <= _now():
                return None
            return {"agent_id": row.agent_id, "turn_id": row.turn_id,
                    "amos_task_id": row.amos_task_id, "acquired_at": row.acquired_at,
                    "expires_at": row.expires_at}
        finally:
            db.close()
