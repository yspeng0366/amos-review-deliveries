"""Cue unknown-recovery regressions (2026-12-11).

Two linked defects stranded real Cue tasks in `unknown` until a human
ran coordinator/run by hand:
  1. Adapter: first poll after submit can still see the PREVIOUS
     turn's stale provider status "stopped" while this turn's window
     holds only the just-sent user_message. That was misreported as
     unknown/stopped_unclassified; it is a pending turn -> running.
  2. Worker: a non-provisional unknown task was break + safe-ack
     removed and `unknown` was not RESCHEDULABLE, so nobody ever
     polled it again. Unknown WITH a provider_ref is resumable
     read-only poll/collect (the dispatch record prevents resend)
     and must be rescheduled; unknown WITHOUT one is safe-acked so
     it cannot spin the queue.
All HTTP is faked (httpx.MockTransport / in-process fake adapter).
"""
from datetime import datetime, timezone

import httpx
import pytest

from app.adapters import ManusCueAdapter
from app.adapters.base import AdapterHealth, BaseAdapter, SubmitResult
from app.db import SessionLocal
from app.queue import InMemoryQueue
from app.tasks import TaskService
import app.worker as worker_mod
from app.worker import RESCHEDULABLE, drive_queue, is_safe_ack, process_task
from test_manus_adapter import BOUND, FUTURE, KEY, FakeManus, ev


@pytest.fixture(autouse=True)
def _fast_poll(monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)


# --- 1. Stale stopped + only user_message in window -> running --------------

def test_stale_stopped_with_only_user_message_is_turn_pending(monkeypatch):
    monkeypatch.setenv("MANUS_TEST_KEY", KEY)
    fake = FakeManus()
    adapter = ManusCueAdapter(
        "cue", config={"secret_ref": "env:MANUS_TEST_KEY", "agent_task_id": BOUND},
        transport=httpx.MockTransport(fake.handler))
    adapter.submit({"task_id": "amos-pending", "objective": "hi"})
    # Provider still reports the previous turn's stopped state; this
    # turn's window holds only the submitted user_message. The old
    # turn's stop lifecycle event predates the submit marker.
    fake.task_status = "stopped"
    fake.events = [
        ev("user_message", FUTURE, user_message={"content": "hi"}),
        ev("status_update", 1000, status_update={"agent_status": "stopped",
                                                  "brief": "previous turn"}),
    ]
    st = adapter.get_status(BOUND)
    assert st["status"] == "running" and st["stop_reason"] == "turn_pending"
    # collect must not fabricate an envelope for a pending turn
    res = adapter.collect_result(BOUND)
    assert res["status"] == "running" and "protocol_version" not in res


def test_true_idle_stop_stays_unknown(monkeypatch):
    # Guard against overcorrection: a stop lifecycle event with no
    # turn activity, and a window with no events at all, stay unknown
    # (never running, never succeeded).
    monkeypatch.setenv("MANUS_TEST_KEY", KEY)
    fake = FakeManus()
    adapter = ManusCueAdapter(
        "cue", config={"secret_ref": "env:MANUS_TEST_KEY", "agent_task_id": BOUND},
        transport=httpx.MockTransport(fake.handler))
    adapter.submit({"task_id": "amos-idle", "objective": "hi"})
    fake.task_status = "stopped"
    fake.events = [ev("status_update", FUTURE,
                      status_update={"agent_status": "stopped", "brief": "idle stop"})]
    st = adapter.get_status(BOUND)
    assert st["status"] == "unknown" and st["stop_reason"] == "stopped_unclassified"
    fake.events = []
    st = adapter.get_status(BOUND)
    assert st["status"] == "unknown" and st["stop_reason"] == "stopped_unclassified"


# --- Fake adapter: submit outcome unknown, then scripted polls --------------

class UnknownThenDoneAdapter(BaseAdapter):
    """submit lands outcome_unknown with a provider_ref; get_status
    walks the script (then succeeded); collect returns an envelope."""
    adapter_type = "rest"

    def __init__(self, agent_id="mock-agent", script=()):
        super().__init__(agent_id)
        self.script = list(script)
        self.submits = 0
        self.polls = 0
        self._task_id = None

    def discover_capabilities(self):
        return []

    def health_check(self):
        return AdapterHealth(status="healthy", detail="fake")

    def submit(self, task):
        self.submits += 1
        self._task_id = task.get("task_id")
        return SubmitResult(provider_ref="ref-unknown-1",
                            status="outcome_unknown", detail={})

    def get_status(self, provider_ref):
        self.polls += 1
        status = self.script.pop(0) if self.script else "succeeded"
        return {"status": status, "provider_ref": provider_ref}

    def collect_result(self, provider_ref):
        return {"protocol_version": "1.0", "task_id": self._task_id,
                "agent_id": self.agent_id, "provider_ref": provider_ref,
                "status": "succeeded", "summary": "recovered result",
                "artifacts": [], "evidence": [], "warnings": [], "usage": {},
                "completed_at": datetime.now(timezone.utc).isoformat()}

    def cancel(self, provider_ref):
        return {"status": "cancelled", "provider_ref": provider_ref}

    def continue_task(self, provider_ref, user_input):
        return {"status": "running", "provider_ref": provider_ref}


# --- 2. unknown + provider_ref is driven to completion via the queue --------

def test_unknown_with_provider_ref_rescheduled_to_completion(db):
    # 5 unknown polls outlast one process_task call (3 poll rounds):
    # the queue itself must reschedule (not safe-ack) and redeliver.
    shared = UnknownThenDoneAdapter(script=["unknown"] * 5)
    svc = TaskService(db, adapter_factory=lambda aid: shared)
    t = svc.create(objective="job", agent_id="mock-agent")
    q = InMemoryQueue(reschedule_delay=0.01)
    q.enqueue(t.task_id)
    stats = drive_queue(SessionLocal, q, "worker-unknown",
                        adapter_factory=lambda aid: shared, max_cycles=60)
    task = TaskService(SessionLocal()).get(t.task_id)
    assert task.status == "succeeded"
    assert task.result and task.result["summary"] == "recovered result"
    assert stats["rescheduled"] >= 1  # unknown was redelivered, not acked away
    assert stats["statuses"].get(t.task_id) == "succeeded"
    assert shared.submits == 1 and shared.polls >= 6
    assert "unknown" in RESCHEDULABLE
    assert not is_safe_ack("unknown", has_provider_ref=True)
    assert not is_safe_ack("unknown")  # no proof of no-ref -> not acked


# --- 3. unknown without provider_ref is safe-acked, never spins ------------

def test_unknown_without_provider_ref_safe_acked_no_spin(db):
    shared = UnknownThenDoneAdapter()
    svc = TaskService(db, adapter_factory=lambda aid: shared)
    t = svc.create(objective="job", agent_id="mock-agent")
    t.status = "unknown"  # landed unknown with nothing to poll against
    t.provider_ref = None
    db.commit()
    q = InMemoryQueue(reschedule_delay=0.01)
    q.enqueue(t.task_id)
    stats = drive_queue(SessionLocal, q, "worker-unknown",
                        adapter_factory=lambda aid: shared, max_cycles=20)
    assert stats["processed"] == 1
    assert stats["acked"] == 1 and stats["rescheduled"] == 0
    assert len(q) == 0
    assert TaskService(SessionLocal()).get(t.task_id).status == "unknown"
    assert shared.submits == 0 and shared.polls == 0
    assert is_safe_ack("unknown", has_provider_ref=False)


# --- 4. Resuming unknown never resubmits (dispatch record guard) ------------

def test_unknown_resume_never_resubmits(db):
    shared = UnknownThenDoneAdapter(script=["unknown"] * 10)
    svc = TaskService(db, adapter_factory=lambda aid: shared)
    t = svc.create(objective="job", agent_id="mock-agent")
    t = svc.dispatch(t.task_id)
    assert t.status == "unknown" and t.provider_ref == "ref-unknown-1"
    # Repeated worker drives + a duplicate dispatch attempt: poll-only.
    assert process_task(db, t.task_id, "worker-unknown",
                        adapter_factory=lambda aid: shared) == "unknown"
    svc.dispatch(t.task_id)  # deduped by the dispatch record
    assert process_task(db, t.task_id, "worker-unknown",
                        adapter_factory=lambda aid: shared) == "unknown"
    assert shared.submits == 1  # exactly one external submission, ever
    assert shared.polls >= 6    # both drives kept polling read-only

# --- 5. Provisional marker gate is Cue-only (R1 review regression) ----------

def test_provisional_marker_gate_rejects_non_cue_agent(db):
    # The [AMOS-CUE-VERIFY-...] provisional path is Cue-specific: a
    # configured non-Cue agent with unverified submit must NOT qualify
    # in either the worker gate or coordinator planning, while Cue in
    # the same state still does.
    from types import SimpleNamespace

    from app.coordinator import Coordinator
    from app.models import Agent, AgentCapability
    from app.worker import is_provisional_marker_task

    marker = ("[AMOS-CUE-VERIFY-0123456789ab] Reply with exactly this marker "
              "and one short sentence confirming you received this task via AMOS. "
              "Do not use tools, do not browse, do not create files.")
    for aid in ("cue", "other-agent"):
        db.add(Agent(agent_id=aid, display_name=aid, provider="test",
                     adapter_type="rest", status="configured"))
        db.add(AgentCapability(agent_id=aid, name="submit",
                               direction="inbound_to_agent", verified=False))
    db.commit()

    cue_task = SimpleNamespace(agent_id="cue", objective=marker)
    other_task = SimpleNamespace(agent_id="other-agent", objective=marker)
    assert is_provisional_marker_task(db, cue_task) is True
    assert is_provisional_marker_task(db, other_task) is False

    coord = Coordinator(db)
    facts = {a.agent_id: coord._agent_facts(a, marker)
             for a in db.query(Agent).all()}
    assert facts["cue"]["provisional_dispatchable"] is True
    assert facts["other-agent"]["provisional_dispatchable"] is False


# --- 3. Parent auto-synthesis: zero-manual close-out -------------------------

def test_parent_auto_synthesized_when_child_terminal(db):
    """Child succeeded via worker -> parent must aggregate to succeeded
    WITHOUT any manual coordinator/run (batch3 prod observation:
    child auto-recovered unknown->running->succeeded in 16s but the
    parent stranded in planned)."""
    from app.models import Task
    shared = UnknownThenDoneAdapter(script=["unknown"])
    svc = TaskService(db, adapter_factory=lambda aid: shared)
    parent = svc.create(objective="parent job", agent_id=None)
    parent.status = "planned"
    child = svc.create(objective="child job", agent_id="mock-agent")
    child.parent_task_id = parent.task_id
    db.commit()
    q = InMemoryQueue(reschedule_delay=0.01)
    q.enqueue(child.task_id)
    drive_queue(SessionLocal, q, "worker-parent",
                adapter_factory=lambda aid: shared,
                max_cycles=60)
    db2 = SessionLocal()
    assert db2.get(Task, child.task_id).status == "succeeded"
    assert db2.get(Task, parent.task_id).status == "succeeded"
    db2.close()


def test_startup_sweep_synthesizes_stranded_parent(db):
    """Parent planned + all children already terminal (pre-fix prod
    state) is aggregated by the startup sweep, no dispatch."""
    from app.models import Task
    from app.worker import synthesize_ready_parents
    svc = TaskService(db)
    parent = svc.create(objective="stranded parent", agent_id=None)
    parent.status = "planned"
    child = svc.create(objective="done child", agent_id="mock-agent")
    child.parent_task_id = parent.task_id
    child.status = "succeeded"
    db.commit()
    assert synthesize_ready_parents(db) >= 1
    assert db.get(Task, parent.task_id).status == "succeeded"
