"""Worker — drains the queue and drives tasks through the TaskService.

For each dequeued task id the worker:
  1. acquires the DB lease (fencing token increments),
  2. dispatches if queued/planned, then polls and collects,
  3. releases the lease and acks the queue entry.
A stale worker (lease lost) gets StaleFencing from the service and stops
writing — that is the fencing guarantee. Run as: python -m app.worker
"""
import re
import time
from .db import SessionLocal
from .queue import queue_from_env
from .tasks import TaskService, StaleFencing, TaskNotFound
from .task_state import is_terminal

POLL_ROUNDS = 3
POLL_INTERVAL = 2.0

# Provisional verification whitelist: Cue (agent_id == "cue" ONLY),
# while configured with submit not yet verified, may be leased/driven
# by the worker ONLY for this exact marker objective. This mirrors
# coordinator.plan's provisional gate; it does not make Cue generally
# dispatchable, and no other agent may use the Cue marker path.
_PROVISIONAL_MARKER_RE = re.compile(
    r"^\[AMOS-CUE-VERIFY-[0-9a-f]{12}\] Reply with exactly this marker "
    r"and one short sentence confirming you received this task via AMOS\. "
    r"Do not use tools, do not browse, do not create files\.$")

def is_provisional_marker_task(db, task) -> bool:
    """True only for the strict Cue verification-marker child of Cue
    itself while configured and not yet submit-verified. The marker
    is Cue-specific; a non-Cue agent can never qualify."""
    if task.agent_id != "cue" or not _PROVISIONAL_MARKER_RE.fullmatch(task.objective or ""):
        return False
    from .models import Agent, AgentCapability
    agent = db.get(Agent, task.agent_id)
    if agent is None or agent.status != "configured" or agent.adapter_type == "manual_handoff":
        return False
    submit = (db.query(AgentCapability)
              .filter_by(agent_id=task.agent_id, name="submit").first())
    return submit is not None and not submit.verified

def synthesize_ready_parent(db, task) -> None:
    """Zero-manual parent close-out: when a child reaches a terminal
    state, aggregate its parent via Coordinator.synthesize so the
    parent does not strand in `planned` waiting for a manual
    coordinator/run. Synthesis is read-only w.r.t. providers (no
    dispatch, no poll) and idempotent; failures never mask the
    child's own terminal outcome."""
    parent_id = getattr(task, "parent_task_id", None)
    if not parent_id or not is_terminal(task.status):
        return
    try:
        from .coordinator import Coordinator
        Coordinator(db).synthesize(parent_id)
    except Exception:
        db.rollback()

def synthesize_ready_parents(db) -> int:
    """Startup sweep: parents whose children are ALL terminal but that
    never got synthesized (e.g. child finished before this fix was
    deployed) are aggregated now. Returns parents synthesized."""
    from .models import Task
    parents = (db.query(Task)
               .filter(Task.parent_task_id.is_(None),
                       Task.status.in_(["planned", "queued", "dispatched", "running"]))
               .all())
    done = 0
    for parent in parents:
        children = db.query(Task).filter_by(parent_task_id=parent.task_id).all()
        if children and all(is_terminal(c.status) for c in children):
            try:
                from .coordinator import Coordinator
                Coordinator(db).synthesize(parent.task_id)
                done += 1
            except Exception:
                db.rollback()
    return done


def process_task(db, task_id: str, owner: str, adapter_factory=None) -> str:
    svc = TaskService(db, adapter_factory=adapter_factory)
    try:
        task = svc.get(task_id)
    except TaskNotFound:
        return "missing"
    if is_terminal(task.status):
        synthesize_ready_parent(db, task)
        return task.status
    provisional_marker = is_provisional_marker_task(db, task)
    token = svc.acquire_lease(task_id, owner)
    try:
        if task.status in ("draft", "planned", "queued", "approval_required"):
            task = svc.dispatch(task_id, owner, token)
        for _ in range(POLL_ROUNDS):
            # unknown WITH a provider_ref is resumable read-only work:
            # poll/collect can still resolve it and the dispatch record
            # makes resubmission impossible, so keep driving it. Only an
            # unknown task with nothing to poll (no provider_ref) stops
            # here; it is safe-acked by the caller instead of spinning.
            if is_terminal(task.status) or (
                    task.status == "unknown" and not provisional_marker
                    and not task.provider_ref):
                break
            if task.status in ("waiting_user", "waiting_external") and not provisional_marker:
                break
            task = svc.poll(task_id, owner, token)
            if task.status == "verifying":
                task = svc.collect(task_id, owner, token)
                break
            if task.status in ("waiting_user", "waiting_external"):
                break  # still waiting after a fresh poll; redelivery retries later
            time.sleep(POLL_INTERVAL)
        synthesize_ready_parent(db, task)
        return task.status
    finally:
        try:
            svc.release_lease(task_id, owner, token)
        except StaleFencing:
            pass  # lease was taken over; nothing to release

def has_provider_ref(db, task_id: str) -> bool | None:
    """True/False whether the persisted task carries a provider_ref to
    poll/collect against; None when the task no longer exists."""
    from .models import Task
    task = db.get(Task, task_id)
    if task is None:
        return None
    return bool(task.provider_ref)

def is_safe_ack(status: str, has_provider_ref: bool | None = None) -> bool:
    """Ack policy (issue 7): a queue message may be acked only when the
    task has reached a persisted safe point — a terminal state, a
    waiting state, or the task no longer exists.

    `unknown` is NOT a safe point by itself: with a provider_ref (and
    its dispatch record, which prevents any resubmission) it is
    resumable read-only poll/collect work and must be rescheduled, not
    acked away — acking it strands the task until manual intervention.
    Only an unknown task proven to have NO provider_ref (nothing to
    poll) is safe-acked, so it cannot spin the queue. Callers must pass
    has_provider_ref for unknown; without that proof it is not acked."""
    from .models import TASK_TERMINAL
    if status == "unknown":
        return has_provider_ref is False
    return status in set(TASK_TERMINAL) | {"waiting_user", "waiting_external", "missing"}

RESCHEDULABLE = ("queued", "dispatched", "running", "verifying", "unknown")
"""Statuses a worker cycle may legitimately end in while work remains:
the task is re-delivered (InMemoryQueue.reschedule with backoff, or
Redis pending/claim) and driven further — poll/collect only, since the
dispatch record makes any resubmission impossible. `unknown` belongs
here only when it carries a provider_ref; _settle_queue_entry checks
that before rescheduling and safe-acks the no-ref case instead."""

def _settle_queue_entry(queue, task_id: str, status: str,
                        ref: bool | None) -> str | None:
    """Ack at a persisted safe point, else reschedule unfinished work.
    Returns "acked", "rescheduled", or None (left pending for queue
    recovery). An unknown task with a provider_ref is rescheduled for
    further read-only poll/collect; without one it is safe-acked."""
    if is_safe_ack(status, has_provider_ref=ref):
        queue.ack(task_id)
        return "acked"
    if status in RESCHEDULABLE and hasattr(queue, "reschedule"):
        queue.reschedule(task_id)
        return "rescheduled"
    return None

def requeue_dispatchable(db) -> int:
    """Startup recovery: tasks persisted in the DB but not being driven
    are enqueued. The DB is the source of truth; the queue only wakes
    the worker. R2: besides never-dispatched tasks (draft/planned/
    queued), tasks that were already submitted and are still active
    (dispatched/running/verifying) or outcome-unknown are recovered
    too — but ONLY when a DispatchRecord proves the submission state,
    so recovery can continue poll/collect and can never resubmit."""
    from .models import DispatchRecord, Task
    from .queue import get_queue
    fresh = (db.query(Task).filter(Task.agent_id.isnot(None),
                                   Task.status.in_(["draft", "planned", "queued"]))
             .all())
    recoverable_ids = {r.task_id for r in db.query(DispatchRecord).all()}
    active = (db.query(Task).filter(Task.agent_id.isnot(None),
                                     Task.status.in_(["dispatched", "running", "verifying", "unknown",
                                                      "waiting_user", "waiting_external"]))
              .all())
    # Waiting tasks are normally safe-acked and not worker-driven; the
    # strict provisional verification marker is the sole exception, so a
    # marker holder that finished remotely can be collected and release
    # the shared conversation lock for the queued verification child.
    rows = fresh + [t for t in active
                    if t.task_id in recoverable_ids
                    and (t.status not in ("waiting_user", "waiting_external")
                         or is_provisional_marker_task(db, t))]
    synthesize_ready_parents(db)
    q = get_queue()
    for t in rows:
        q.enqueue(t.task_id)
    return len(rows)

def drive_queue(db_factory, queue, owner: str, adapter_factory=None,
                max_cycles: int = 200, idle_sleep: float = 0.02) -> dict:
    """Bounded worker loop over a queue (used by tests and embedders;
    main() runs the same handling unbounded). Each cycle: recover
    claimed-pending work first (Redis), then dequeue one task, process
    it, ack ONLY at a persisted safe point, and reschedule unfinished
    tasks through the queue's own mechanism. Stops after a few idle
    cycles once the queue is drained."""
    stats = {"processed": 0, "acked": 0, "rescheduled": 0, "statuses": {}}
    idle = 0
    for _ in range(max_cycles):
        task_id = None
        if hasattr(queue, "claim_pending"):
            claimed = queue.claim_pending()
            if claimed:
                task_id = claimed[0]
        if task_id is None:
            task_id = queue.dequeue(timeout=0.1)
        if task_id is None:
            idle += 1
            pending = len(queue) if hasattr(queue, "__len__") else 0
            if idle >= 3 and pending == 0:
                break
            time.sleep(idle_sleep)
            continue
        idle = 0
        db = db_factory()
        ref = None
        try:
            status = process_task(db, task_id, owner, adapter_factory=adapter_factory)
            ref = has_provider_ref(db, task_id)
        except Exception:
            status = "error"  # not acked, not rescheduled by hand: queue recovery owns it
        finally:
            db.close()
        stats["processed"] += 1
        stats["statuses"][task_id] = status
        settled = _settle_queue_entry(queue, task_id, status, ref)
        if settled == "acked":
            stats["acked"] += 1
        elif settled == "rescheduled":
            stats["rescheduled"] += 1
    return stats

def main():  # pragma: no cover - runtime entry point
    import os
    owner = os.environ.get("WORKER_ID", "worker-1")
    q = queue_from_env()
    db = SessionLocal()
    try:
        n = requeue_dispatchable(db)
    finally:
        db.close()
    print(f"amos worker {owner} listening on {q.name} queue (requeued {n})")
    while True:
        # recover work from dead consumers before taking new messages
        if hasattr(q, "claim_pending"):
            for task_id in q.claim_pending():
                db = SessionLocal()
                try:
                    status = process_task(db, task_id, owner)
                    _settle_queue_entry(q, task_id, status,
                                        has_provider_ref(db, task_id))
                except Exception:
                    pass  # not acked: stays pending for the next claim cycle
                finally:
                    db.close()
        task_id = q.dequeue(timeout=5.0)
        if task_id is None:
            continue
        db = SessionLocal()
        try:
            status = process_task(db, task_id, owner)
            # ack ONLY at a persisted safe point (issue 7); unfinished
            # (incl. unknown with a provider_ref) is redelivered (R2)
            _settle_queue_entry(q, task_id, status,
                                has_provider_ref(db, task_id))
        except Exception:
            pass  # not acked: pending recovery will redeliver it
        finally:
            db.close()

if __name__ == "__main__":  # pragma: no cover
    main()
