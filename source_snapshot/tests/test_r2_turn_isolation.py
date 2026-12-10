"""M2-1D-C R2 — Cue turn isolation tests.

Two AMOS tasks share ONE Cue Agent conversation (same provider_ref).
Turns are addressed by turn_id / amos_task_id, never by the shared
conversation's global latest; submissions are serialized by the
DB-persisted per-agent conversation lock. All HTTP goes to the local
Mock Manus server from the M2-1D-C E2E module — no real API.
"""
import threading
import pytest
from app import registry as reg
from app.db import SessionLocal
from app.models import AdapterTurn, AgentConversationLock, DispatchRecord
from app.seed_data import SEED_AGENTS
from app.tasks import TaskService
from app.turn_store import DBTurnStore
from test_m21dc_e2e import BOUND, KEY, MockManusState, _handler
from http.server import ThreadingHTTPServer

@pytest.fixture()
def manus_server():
    state = MockManusState()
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
    for a in SEED_AGENTS:
        reg.register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
    cue = next(a for a in SEED_AGENTS if a["agent_id"] == "cue")
    limits = dict(cue["limits"] or {})
    limits["adapter_config"] = {"agent_task_id": BOUND, "base_url": manus_server.url}
    reg.update_agent(db, "cue", {"limits": limits, "secret_ref": "env:MANUS_E2E_KEY"})
    from app.models import AgentCapability
    cap = db.query(AgentCapability).filter_by(agent_id="cue", name="submit").one()
    cap.verified = True
    cap.evidence_url = "https://example.invalid/r2-turn-isolation"
    db.commit()
    reg.set_status(db, "cue", "configured")
    return db

def _drive_to_success(svc, task_id, owner):
    tok = svc.acquire_lease(task_id, owner)
    t = svc.poll(task_id, owner, tok)
    if t.status == "verifying":
        t = svc.collect(task_id, owner, tok)
    svc.release_lease(task_id, owner, tok)
    return svc.get(task_id)

def test_store_marks_are_turn_addressed(db):
    store = DBTurnStore(SessionLocal)
    a = store.record_intent("cue", BOUND, "amos-A", submitted_ms=1000)
    b = store.record_intent("cue", BOUND, "amos-B", submitted_ms=2000)
    assert a["turn_id"] != b["turn_id"]
    store.mark(BOUND, "delivered", {"request_id": "r-A"}, turn_id=a["turn_id"])
    assert store.latest(BOUND, "amos-A")["delivery_status"] == "delivered"
    assert store.latest(BOUND, "amos-B")["delivery_status"] == "intent"  # untouched
    store.mark(BOUND, "failed", {}, amos_task_id="amos-B")
    assert store.latest(BOUND, "amos-B")["delivery_status"] == "failed"
    assert store.latest(BOUND, "amos-A")["delivery_status"] == "delivered"  # still untouched

def test_busy_serialization_and_result_isolation(cue_ready, manus_server):
    svc = TaskService(cue_ready)  # default factory: TaskService passes task context
    ta = svc.create(objective="TASK-A", agent_id="cue")
    tok_a = svc.acquire_lease(ta.task_id, "w1")
    ta = svc.dispatch(ta.task_id, "w1", tok_a)
    assert ta.status == "running" and manus_server.sends == 1
    # B tries to submit on the same Cue conversation while A's turn is active
    tb = svc.create(objective="TASK-B", agent_id="cue")
    tok_b = svc.acquire_lease(tb.task_id, "w1")
    tb = svc.dispatch(tb.task_id, "w1", tok_b)
    assert tb.status == "queued"  # deferred, NOT unknown, NOT failed
    assert manus_server.sends == 1  # B provably never sent
    rec_b = cue_ready.get(DispatchRecord, tb.task_id)
    assert rec_b.submit_status == "prepared"
    events = [e.event_type for e in svc.events(tb.task_id)]
    assert "dispatch_deferred_conversation_busy" in events
    # A finishes with A's own reply; the conversation lock is released
    ta = _drive_to_success(svc, ta.task_id, "w1")
    assert ta.status == "succeeded" and "TASK-A" in ta.result["summary"]
    assert cue_ready.get(AgentConversationLock, "cue") is None
    # B now submits and collects B's reply — never A's
    tb = svc.dispatch(tb.task_id, "w1", tok_b)
    assert tb.status == "running" and manus_server.sends == 2
    tb = _drive_to_success(svc, tb.task_id, "w1")
    assert tb.status == "succeeded"
    assert "TASK-B" in tb.result["summary"] and "TASK-A" not in tb.result["summary"]
    # turn rows stayed separate throughout
    rows = {r.amos_task_id: r for r in cue_ready.query(AdapterTurn).all()}
    assert rows[ta.task_id].delivery_status == "delivered"
    assert rows[tb.task_id].delivery_status == "delivered"
    assert rows[ta.task_id].id != rows[tb.task_id].id

def test_rebuild_recovers_each_tasks_turn(cue_ready, manus_server):
    svc = TaskService(cue_ready)
    ta = svc.create(objective="TASK-A", agent_id="cue")
    tok = svc.acquire_lease(ta.task_id, "w1")
    svc.dispatch(ta.task_id, "w1", tok)
    svc.release_lease(ta.task_id, "w1", tok)
    # process restart: brand-new service + adapters; A's turn is found
    # by A's task id, and B remains blocked until A completes
    svc2 = TaskService(SessionLocal())
    tb = svc2.create(objective="TASK-B", agent_id="cue")
    tok_b = svc2.acquire_lease(tb.task_id, "w2")
    tb = svc2.dispatch(tb.task_id, "w2", tok_b)
    assert tb.status == "queued" and manus_server.sends == 1
    ta = _drive_to_success(svc2, ta.task_id, "w2")
    assert ta.status == "succeeded" and "TASK-A" in ta.result["summary"]
    tb = svc2.dispatch(tb.task_id, "w2", tok_b)
    tb = _drive_to_success(svc2, tb.task_id, "w2")
    assert tb.status == "succeeded" and "TASK-B" in tb.result["summary"]
    assert manus_server.sends == 2

def test_expired_lock_takeover_only_after_terminal(cue_ready, manus_server):
    # FINALFIX semantics supersede the original R2 expectation: an
    # expired lock does NOT free the conversation while the holder's
    # AMOS task is still active. B stays deferred until A reaches a
    # terminal state; then the lock is released and B proceeds.
    svc = TaskService(cue_ready)
    ta = svc.create(objective="TASK-A", agent_id="cue")
    tok_a = svc.acquire_lease(ta.task_id, "w1")
    svc.dispatch(ta.task_id, "w1", tok_a)  # A holds the conversation lock
    lock = cue_ready.get(AgentConversationLock, "cue")
    assert lock is not None
    from datetime import datetime, timezone, timedelta
    lock.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    cue_ready.commit()
    tb = svc.create(objective="TASK-B", agent_id="cue")
    tok_b = svc.acquire_lease(tb.task_id, "w1")
    tb = svc.dispatch(tb.task_id, "w1", tok_b)
    assert tb.status == "queued" and manus_server.sends == 1  # NOT stolen while A runs
    ta = _drive_to_success(svc, ta.task_id, "w1")
    assert ta.status == "succeeded"
    assert cue_ready.get(AgentConversationLock, "cue") is None  # released at terminal
    tb = svc.dispatch(tb.task_id, "w1", tok_b)
    assert tb.status == "running" and manus_server.sends == 2
