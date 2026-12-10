"""M2-1D-C R2 FINALFIX — conversation lock lifecycle safety.

TTL expiry is not remote termination: an active holder keeps its
conversation (poll-time renewal + acquire-side active-holder guard),
an expired lock cannot be resurrected by its old holder, an old
holder cannot renew/release a new holder's lock, and recovery of the
old task (poll/collect to a terminal state) is what frees the
conversation. All HTTP is the local Mock Manus server; no real API.
"""
import threading
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
import pytest
from app import registry as reg
from app.db import SessionLocal
from app.models import AgentConversationLock
from app.seed_data import SEED_AGENTS
from app.tasks import TaskService
from app.turn_store import DBTurnStore
from test_m21dc_e2e import BOUND, KEY, MockManusState, _handler

def _now():
    # SQLite round-trips datetimes as naive UTC; compare in that frame
    return datetime.now(timezone.utc).replace(tzinfo=None)

def _past():
    return _now() - timedelta(seconds=5)

def _soon():
    return _now() + timedelta(seconds=30)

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
    cap.evidence_url = "https://example.invalid/r2-finalfix"
    db.commit()
    reg.set_status(db, "cue", "configured")
    return db

def _dispatch(svc, objective, owner="w1"):
    t = svc.create(objective=objective, agent_id="cue")
    tok = svc.acquire_lease(t.task_id, owner)
    return svc.dispatch(t.task_id, owner, tok), tok

def _expire_lock(db):
    lock = db.get(AgentConversationLock, "cue")
    assert lock is not None
    lock.expires_at = _past()
    db.commit()
    return lock

def test_polling_renews_lock_past_original_ttl(cue_ready, manus_server):
    manus_server.finish_after = 99  # remote stays running throughout
    svc = TaskService(cue_ready)
    ta, tok = _dispatch(svc, "TASK-LONG")
    assert ta.status == "running"
    lock = cue_ready.get(AgentConversationLock, "cue")
    lock.expires_at = _soon()  # nearly expired
    cue_ready.commit()
    holder_turn = lock.turn_id
    for _ in range(3):  # sustained polling keeps the lock alive
        ta = svc.poll(ta.task_id, "w1", tok)
        assert ta.status == "running"
        cue_ready.expire_all()
        lock = cue_ready.get(AgentConversationLock, "cue")
        assert lock is not None and lock.turn_id == holder_turn
        assert lock.expires_at > _soon()  # renewed well beyond the near-expiry
    assert manus_server.sends == 1

def test_expired_holder_cannot_renew_resurrect(db):
    store = DBTurnStore(SessionLocal)
    assert store.acquire_conversation_lock("cue", "turn-1", "amos-1", ttl_seconds=600)
    lock = db.get(AgentConversationLock, "cue")
    lock.expires_at = _past()
    db.commit()
    assert store.renew_conversation_lock("cue", "turn-1", "amos-1") is False
    db.expire_all()
    lock = db.get(AgentConversationLock, "cue")
    assert lock.expires_at < _now()  # untouched, still expired

def test_expired_lock_running_holder_blocks_new_submit(cue_ready, manus_server):
    svc = TaskService(cue_ready)
    ta, tok_a = _dispatch(svc, "TASK-A")
    assert ta.status == "running"
    _expire_lock(cue_ready)
    tb, tok_b = _dispatch(svc, "TASK-B")
    assert tb.status == "queued" and manus_server.sends == 1  # guard refuses the steal

def test_expired_lock_unknown_holder_blocks_new_submit(cue_ready, manus_server):
    manus_server.mode = "send500"  # A's submission outcome becomes unknown
    svc = TaskService(cue_ready)
    ta, tok_a = _dispatch(svc, "TASK-A")
    assert ta.status == "unknown"  # outcome_unknown: NOT terminal, lock retained
    _expire_lock(cue_ready)
    manus_server.mode = "finish"
    tb, tok_b = _dispatch(svc, "TASK-B")
    assert tb.status == "queued" and manus_server.sends == 1

def test_terminal_after_expiry_releases_and_new_task_proceeds(cue_ready, manus_server):
    svc = TaskService(cue_ready)
    ta, tok_a = _dispatch(svc, "TASK-A")
    _expire_lock(cue_ready)
    tb, tok_b = _dispatch(svc, "TASK-B")
    assert tb.status == "queued"
    # recover the OLD task first: poll -> terminal -> lock released
    t = svc.poll(ta.task_id, "w1", tok_a)
    if t.status == "verifying":
        t = svc.collect(ta.task_id, "w1", tok_a)
    assert t.status == "succeeded"
    assert cue_ready.get(AgentConversationLock, "cue") is None
    tb = svc.dispatch(tb.task_id, "w1", tok_b)
    assert tb.status == "running" and manus_server.sends == 2

def test_old_holder_cannot_renew_or_release_new_holders_lock(db):
    store = DBTurnStore(SessionLocal)
    assert store.acquire_conversation_lock("cue", "turn-old", "amos-old", ttl_seconds=600)
    lock = db.get(AgentConversationLock, "cue")
    lock.expires_at = _past()
    db.commit()
    # holder task gone/terminal (no task row) -> steal is allowed
    assert store.acquire_conversation_lock("cue", "turn-new", "amos-new", ttl_seconds=600)
    # old holder is now powerless over the new lock
    assert store.renew_conversation_lock("cue", "turn-old", "amos-old") is False
    store.release_conversation_lock("cue", "turn-old")
    holder = store.conversation_lock_holder("cue")
    assert holder is not None and holder["turn_id"] == "turn-new"

def test_restart_recovers_old_task_before_new_submit(cue_ready, manus_server):
    svc = TaskService(cue_ready)
    ta, tok_a = _dispatch(svc, "TASK-A")
    _expire_lock(cue_ready)
    svc.release_lease(ta.task_id, "w1", tok_a)  # the "crashed" worker's lease is gone with it
    # process restart: brand-new service/session; a new task must NOT
    # jump the queue — the old task is recovered first
    svc2 = TaskService(SessionLocal())
    tb = svc2.create(objective="TASK-B", agent_id="cue")
    tok_b = svc2.acquire_lease(tb.task_id, "w2")
    tb = svc2.dispatch(tb.task_id, "w2", tok_b)
    assert tb.status == "queued" and manus_server.sends == 1
    tok_a2 = svc2.acquire_lease(ta.task_id, "w2")
    t = svc2.poll(ta.task_id, "w2", tok_a2)
    if t.status == "verifying":
        t = svc2.collect(ta.task_id, "w2", tok_a2)
    assert t.status == "succeeded" and "TASK-A" in t.result["summary"]
    tb = svc2.dispatch(tb.task_id, "w2", tok_b)
    assert tb.status == "running" and manus_server.sends == 2

# ---------------- R2 FINALFIX2: waiting-state holder protection --------

def test_waiting_user_holder_blocks_new_submit_after_expiry(cue_ready, manus_server):
    manus_server.mode = "send_waiting"  # delivery "pending" -> waiting_user
    svc = TaskService(cue_ready)
    ta, tok_a = _dispatch(svc, "TASK-A")
    assert ta.status == "waiting_user"  # non-terminal, resumable via continue
    assert cue_ready.get(AgentConversationLock, "cue") is not None
    _expire_lock(cue_ready)
    manus_server.mode = "finish"
    tb, tok_b = _dispatch(svc, "TASK-B")
    assert tb.status == "queued" and manus_server.sends == 1  # waiting holder NOT stealable

def test_waiting_external_holder_blocks_new_submit_after_expiry(cue_ready, manus_server):
    svc = TaskService(cue_ready)
    ta, tok_a = _dispatch(svc, "TASK-A")
    assert ta.status == "running"
    ta = svc.transition(ta, "waiting_external", owner="w1", fencing_token=tok_a)
    _expire_lock(cue_ready)
    tb, tok_b = _dispatch(svc, "TASK-B")
    assert tb.status == "queued" and manus_server.sends == 1

def test_continue_recovers_own_conversation_after_expiry(cue_ready, manus_server):
    manus_server.mode = "send_waiting"
    svc = TaskService(cue_ready)
    ta, tok_a = _dispatch(svc, "TASK-A")
    assert ta.status == "waiting_user"
    _expire_lock(cue_ready)
    manus_server.mode = "finish"
    # the original task resumes: continue re-acquires its OWN lock
    # (expired + same task) and the conversation continues
    ta = svc.continue_task(ta.task_id, "the answer is 42", owner="w1", fencing_token=tok_a)
    assert ta.status == "running"
    assert manus_server.sends == 2
    lock = cue_ready.get(AgentConversationLock, "cue")
    assert lock is not None and lock.amos_task_id == ta.task_id
    assert lock.expires_at > _now()  # live again under the original task
    # and a new task is still locked out afterwards
    tb, tok_b = _dispatch(svc, "TASK-B")
    assert tb.status == "queued" and manus_server.sends == 2

def test_waiting_holder_terminal_frees_lock(cue_ready, manus_server):
    manus_server.mode = "send_waiting"
    svc = TaskService(cue_ready)
    ta, tok_a = _dispatch(svc, "TASK-A")
    assert ta.status == "waiting_user"
    _expire_lock(cue_ready)
    manus_server.mode = "finish"
    ta = svc.cancel(ta.task_id, "w1", tok_a)  # explicit terminal for the holder
    assert ta.status == "cancelled"
    assert cue_ready.get(AgentConversationLock, "cue") is None
    tb, tok_b = _dispatch(svc, "TASK-B")
    assert tb.status == "running" and manus_server.sends == 2
