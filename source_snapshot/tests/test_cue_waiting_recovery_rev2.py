"""Cue waiting_user recovery Rev2 — integration regressions driving the
REAL worker.process_task / drive_queue / TaskService / DB path.

A task stranded in waiting_user with a persisted submitted
DispatchRecord must be re-polled (poll-only, never resubmitted),
collect its later reply exactly once, and park at the durable cap.
"""
import hashlib
from datetime import datetime, timezone

import app.worker as worker_mod
from app.adapters.base import SubmitResult
from app.db import SessionLocal
from app.models import DispatchRecord, TaskEvent
from app.queue import InMemoryQueue
import app.queue as queue_mod
from app.tasks import TaskService, WAITING_RECOVERY_CAP
from app.worker import drive_queue, process_task, requeue_dispatchable


class FakeAdapter:
    """Submit lands waiting_user (transient provider waiting); the
    poll outcome is scripted per test via `poll_status`."""
    def __init__(self):
        self.submits = 0
        self.polls = 0
        self.poll_status = "waiting_user"

    def submit(self, task):
        self.submits += 1
        return SubmitResult(provider_ref="prov-1", status="waiting_user")

    def get_status(self, provider_ref):
        self.polls += 1
        return {"status": self.poll_status, "provider_ref": provider_ref}

    def collect_result(self, provider_ref):
        body = "recovered reply"
        return {"protocol_version": "1.0", "task_id": "x", "agent_id": "cue",
                "provider_ref": provider_ref, "status": "succeeded",
                "summary": body,
                "artifacts": [{"uri": "mock://prov-1/output.txt",
                               "media_type": "text/plain",
                               "sha256": hashlib.sha256(body.encode()).hexdigest(),
                               "size_bytes": len(body.encode())}],
                "evidence": [{"kind": "mock_log", "reference": "mock://prov-1/log",
                              "quote_or_observation": "fake"}],
                "warnings": [], "usage": {},
                "completed_at": datetime.now(timezone.utc).isoformat()}


def _stranded(db, adapter):
    svc = TaskService(db, adapter_factory=lambda a: adapter)
    t = svc.create("list task", agent_id="cue")
    tok = svc.acquire_lease(t.task_id, "w1")
    t = svc.dispatch(t.task_id, "w1", tok)
    assert t.status == "waiting_user"
    svc.release_lease(t.task_id, "w1", tok)
    rec = db.get(DispatchRecord, t.task_id)
    assert rec.submit_status == "submitted" and rec.provider_ref == "prov-1"
    return t.task_id


def test_waiting_user_repolled_and_collected_exactly_once(db, monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    adapter = FakeAdapter()
    tid = _stranded(db, adapter)
    adapter.poll_status = "succeeded"  # provider later stopped + reply
    q = InMemoryQueue(reschedule_delay=0.01)
    q.enqueue(tid)
    stats = drive_queue(SessionLocal, q, "w2",
                        adapter_factory=lambda a: adapter, max_cycles=20)
    task = TaskService(SessionLocal()).get(tid)
    assert task.status == "succeeded"
    assert task.result["summary"] == "recovered reply"
    assert adapter.submits == 1  # poll-only recovery, never resubmitted
    assert stats["statuses"][tid] == "succeeded"
    events = TaskService(SessionLocal()).events(tid)
    terminal = [e for e in events if e.event_type == "result_applied"]
    assert len(terminal) == 1  # exactly one terminal transition
    # duplicate queue delivery after terminal: no poll, no requeue
    polls = adapter.polls
    assert process_task(SessionLocal(), tid, "w3",
                        adapter_factory=lambda a: adapter) == "succeeded"
    assert adapter.polls == polls and adapter.submits == 1


def test_genuine_waiting_reschedules_then_parks_at_durable_cap(db, monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    adapter = FakeAdapter()  # stays waiting_user forever (genuine AskUser)
    tid = _stranded(db, adapter)
    # pre-seed cap-1 durable attempts (simulates prior worker restarts)
    for i in range(WAITING_RECOVERY_CAP - 1):
        db.add(TaskEvent(task_id=tid, event_type="waiting_recovery_poll",
                         detail={"attempt": i + 1}))
    db.commit()
    q = InMemoryQueue(reschedule_delay=0.01)
    q.enqueue(tid)
    drive_queue(SessionLocal, q, "w2", adapter_factory=lambda a: adapter,
                max_cycles=20)
    task = TaskService(SessionLocal()).get(tid)
    assert task.status == "waiting_user"  # parked, not faked terminal
    assert adapter.submits == 1
    polls = adapter.polls
    # cap reached: further drives must not poll again
    assert process_task(SessionLocal(), tid, "w3",
                        adapter_factory=lambda a: adapter) == "waiting_user"
    assert adapter.polls == polls


def test_waiting_recovery_reschedule_redelivery(db, monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    adapter = FakeAdapter()
    tid = _stranded(db, adapter)
    q = InMemoryQueue(reschedule_delay=0.01)
    q.enqueue(tid)
    # first drive: still waiting -> waiting_recovery -> queue reschedules;
    # flip provider to succeeded via poll count hook
    orig = adapter.get_status
    def flip(ref):
        out = orig(ref)
        if adapter.polls >= 1:
            adapter.poll_status = "succeeded"
        return out
    adapter.get_status = flip
    stats = drive_queue(SessionLocal, q, "w2",
                        adapter_factory=lambda a: adapter, max_cycles=30)
    assert TaskService(SessionLocal()).get(tid).status == "succeeded"
    assert stats["rescheduled"] >= 1
    assert adapter.submits == 1


def test_non_submitted_record_never_activates_recovery(db, monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    for bad in ("prepared", "submitting", "failed", "outcome_unknown"):
        adapter = FakeAdapter()
        tid = _stranded(db, adapter)
        rec = db.get(DispatchRecord, tid)
        rec.submit_status = bad
        db.commit()
        assert process_task(SessionLocal(), tid, "w2",
                            adapter_factory=lambda a: adapter) == "waiting_user"
        assert adapter.polls == 0 and adapter.submits == 1


def test_missing_provider_ref_never_activates_recovery(db, monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    adapter = FakeAdapter()
    tid = _stranded(db, adapter)
    rec = db.get(DispatchRecord, tid)
    rec.provider_ref = None
    db.commit()
    assert process_task(SessionLocal(), tid, "w2",
                        adapter_factory=lambda a: adapter) == "waiting_user"
    assert adapter.polls == 0


def test_startup_requeue_includes_submitted_waiting_only(db, monkeypatch):
    adapter = FakeAdapter()
    tid = _stranded(db, adapter)
    q = InMemoryQueue()
    monkeypatch.setattr(queue_mod, "get_queue", lambda: q)
    n = requeue_dispatchable(SessionLocal())
    assert n == 1 and len(q) == 1
    # non-submitted waiting task is not resurrected
    rec = db.get(DispatchRecord, tid)
    rec.submit_status = "prepared"
    db.commit()
    q2 = InMemoryQueue()
    monkeypatch.setattr(queue_mod, "get_queue", lambda: q2)
    assert requeue_dispatchable(SessionLocal()) == 0 and len(q2) == 0


def _waiting_event(ts, etype="AskUser"):
    ev = {"type": "status_update",
          "status_update": {"agent_status": "waiting",
                            "status_detail": {"waiting_for_event_type": etype,
                                              "waiting_for_event_id": "e1"}}}
    if ts is not None:
        ev["timestamp"] = ts
    return ev


def test_waiting_kind_marker_window_filtering():
    from app.adapters.manus_cue import ManusCueAdapter
    stale = [_waiting_event(1000)]
    # stale event before marker: ignored
    assert ManusCueAdapter._waiting_kind(stale, marker=2000) == (None, None)
    # boundary event exactly at marker: counts
    assert ManusCueAdapter._waiting_kind([_waiting_event(2000)], marker=2000)[0] == "ask"
    # missing timestamp with marker: excluded (fail closed)
    assert ManusCueAdapter._waiting_kind([_waiting_event(None)], marker=2000) == (None, None)
    # invalid timestamp with marker: excluded
    bad = _waiting_event("not-a-ts")
    assert ManusCueAdapter._waiting_kind([bad], marker=2000) == (None, None)
    # in-window genuine waiting still classified
    assert ManusCueAdapter._waiting_kind([_waiting_event(3000)], marker=2000)[0] == "ask"
