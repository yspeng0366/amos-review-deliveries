"""M2-1D-C R2 — Worker continuation tests.

The REAL InMemoryQueue drives the loop: API-created task -> queue ->
worker cycle ends with the remote still running -> the QUEUE's own
reschedule mechanism redelivers it (no manual second process_task
call) -> remote finishes -> result collected and persisted. External
submissions stay at exactly 1 throughout.
"""
import os, threading
from http.server import ThreadingHTTPServer
import pytest
from app import registry as reg
from app.db import SessionLocal
from app.queue import InMemoryQueue, get_queue
from app.seed_data import SEED_AGENTS
from app.tasks import TaskService
from app.worker import drive_queue, requeue_dispatchable
import app.worker as worker_mod
import app.queue as queue_mod
from test_m21dc_e2e import BOUND, KEY, MockManusState, _handler

@pytest.fixture()
def manus_server():
    state = MockManusState()
    state.finish_after = 5  # outlasts one process_task call (3 poll rounds)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    state.url = f"http://127.0.0.1:{srv.server_address[1]}"
    yield state
    srv.shutdown()

@pytest.fixture()
def cue_ready(db, manus_server, monkeypatch):
    monkeypatch.setenv("MANUS_E2E_KEY", KEY)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    for a in SEED_AGENTS:
        reg.register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
    cue = next(a for a in SEED_AGENTS if a["agent_id"] == "cue")
    limits = dict(cue["limits"] or {})
    limits["adapter_config"] = {"agent_task_id": BOUND, "base_url": manus_server.url}
    reg.update_agent(db, "cue", {"limits": limits, "secret_ref": "env:MANUS_E2E_KEY"})
    from app.models import AgentCapability
    cap = db.query(AgentCapability).filter_by(agent_id="cue", name="submit").one()
    cap.verified = True
    cap.evidence_url = "https://example.invalid/r2-worker-queue"
    db.commit()
    reg.set_status(db, "cue", "configured")
    return db

def test_inmemory_queue_drives_running_task_to_completion(cue_ready, manus_server):
    from fastapi.testclient import TestClient
    from app.api import app
    client = TestClient(app)
    H = {"Authorization": "Bearer " + os.environ["ADMIN_BOOTSTRAP_TOKEN"]}
    r = client.post("/tasks", json={"objective": "TASK-WORKER", "agent_id": "cue"}, headers=H)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    q = get_queue()  # the real process queue the API enqueued into
    assert isinstance(q, InMemoryQueue)
    q.reschedule_delay = 0.05  # test-speed backoff; still a real delay mechanism
    stats = drive_queue(SessionLocal, q, "worker-r2", max_cycles=60)
    task = TaskService(SessionLocal()).get(tid)
    assert task.status == "succeeded"
    assert task.result and "TASK-WORKER" in task.result["summary"]
    assert manus_server.sends == 1  # rescheduling never resubmits
    assert stats["statuses"].get(tid) == "succeeded"
    assert stats["rescheduled"] >= 1  # the queue itself redelivered the running task

def test_restart_recovery_picks_up_active_task(cue_ready, manus_server, monkeypatch):
    svc = TaskService(cue_ready)
    t = svc.create(objective="TASK-RESTART", agent_id="cue")
    tok = svc.acquire_lease(t.task_id, "w1")
    t = svc.dispatch(t.task_id, "w1", tok)
    assert t.status == "running"
    svc.release_lease(t.task_id, "w1", tok)
    # "restart": a fresh queue; startup recovery must find the ACTIVE
    # task (it has a dispatch record) — the old scan only saw queued ones
    q2 = InMemoryQueue(reschedule_delay=0.05)
    monkeypatch.setattr(queue_mod, "get_queue", lambda: q2)
    n = requeue_dispatchable(SessionLocal())
    assert n >= 1 and len(q2) >= 1
    stats = drive_queue(SessionLocal, q2, "worker-r2", max_cycles=60)
    task = TaskService(SessionLocal()).get(t.task_id)
    assert task.status == "succeeded" and "TASK-RESTART" in task.result["summary"]
    assert manus_server.sends == 1  # recovery continued poll/collect only

def test_recovery_ignores_waiting_and_terminal(cue_ready, monkeypatch):
    svc = TaskService(cue_ready)
    done = svc.create(objective="TASK-DONE", agent_id="cue")
    tok = svc.acquire_lease(done.task_id, "w1")
    svc.dispatch(done.task_id, "w1", tok)
    t = svc.get(done.task_id)
    for _ in range(8):
        t = svc.poll(done.task_id, "w1", tok)
        if t.status == "verifying":
            t = svc.collect(done.task_id, "w1", tok)
            break
    assert svc.get(done.task_id).status == "succeeded"
    q2 = InMemoryQueue()
    monkeypatch.setattr(queue_mod, "get_queue", lambda: q2)
    requeue_dispatchable(SessionLocal())
    assert len(q2) == 0  # terminal work is never resurrected
