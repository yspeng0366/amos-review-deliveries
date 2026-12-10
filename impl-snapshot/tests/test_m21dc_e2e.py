"""M2-1D-C end-to-end integration tests.

The full AMOS-internal chain — Registry -> Adapter Factory -> Manus
Adapter -> Coordinator / Worker / API — runs against a deterministic
Mock Manus HTTP server on localhost (real HTTP, real default factory,
DB-persisted turn store). NO real Manus API is contacted: the adapter's
base_url points at the local server and the credential is a test-only
fake in a test-only environment variable.
"""
import json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from app import registry as reg
from app.coordinator import Coordinator
from app.models import AgentCapability, DispatchRecord
from app.seed_data import SEED_AGENTS
from app.tasks import TaskService

KEY = "e2e-test-key-not-a-real-secret"
BOUND = "agent-task-e2e-001"

class MockManusState:
    def __init__(self):
        self.sends = 0
        self.send_contents = []
        self.detail_calls = 0
        self.mode = "finish"          # finish | error | stop_no_evidence | send500
        self.finish_after = 1         # detail calls before the task stops
        self._events = None

    def events(self):
        if self._events is None:
            now = int(time.time() * 1000)
            last = self.send_contents[-1] if self.send_contents else ""
            reply = f"Done: {last}" if last.startswith("TASK-") else "Done: the answer is 42."
            self._events = [
                {"type": "status_update", "timestamp": str(now + 2),
                 "status_update": {"agent_status": "stopped", "brief": "Cue finished working"}},
                {"type": "assistant_message", "timestamp": str(now + 1),
                 "assistant_message": {"content": reply}},
                {"type": "status_update", "timestamp": str(now),
                 "status_update": {"agent_status": "running", "brief": "Cue is running"}},
            ]
        return self._events

    def task_status(self):
        if self.mode == "error":
            return "error"
        if self.mode == "stop_no_evidence":
            return "stopped"
        return "stopped" if self.detail_calls >= self.finish_after else "running"

def _handler(state):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep test output clean
            pass
        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def _auth_ok(self):
            return self.headers.get("x-manus-api-key") == KEY
        def do_POST(self):
            if not self._auth_ok():
                return self._json(401, {"ok": False, "error": {"code": "unauthorized", "message": "bad key"}})
            if self.path.endswith("task.sendMessage"):
                state.sends += 1
                state._events = None  # a new turn gets fresh events/timestamps
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(n) or b"{}")
                    state.send_contents.append((body.get("message") or {}).get("content") or "")
                except Exception:
                    state.send_contents.append("")
                if state.mode == "send_waiting":
                    return self._json(200, {"ok": True, "status": "pending", "request_id": "mock-req-wait"})
                if state.mode == "send500":
                    return self._json(500, {"ok": False, "error": {"code": "boom", "message": "simulated 5xx"}})
                return self._json(200, {"ok": True, "status": "delivered", "request_id": "req-e2e-1"})
            if self.path.endswith("task.stop"):
                return self._json(200, {"ok": True, "status": "stopped"})
            return self._json(404, {"ok": False, "error": {"code": "not_found", "message": "nope"}})
        def do_GET(self):
            if not self._auth_ok():
                return self._json(401, {"ok": False, "error": {"code": "unauthorized", "message": "bad key"}})
            if self.path.startswith("/v2/task.detail"):
                state.detail_calls += 1
                return self._json(200, {"ok": True, "task": {"id": BOUND, "status": state.task_status(),
                                                             "title": "Cue Agent"}})
            if self.path.startswith("/v2/task.listMessages"):
                msgs = state.events() if state.task_status() == "stopped" and state.mode == "finish" else []
                return self._json(200, {"ok": True, "messages": msgs})
            if self.path.startswith("/v2/artifact.list"):
                return self._json(200, {"ok": True, "artifacts": []})
            if self.path.startswith("/v2/user.me"):
                return self._json(200, {"ok": True, "email": "e2e@example.com", "name": "E2E"})
            return self._json(404, {"ok": False, "error": {"code": "not_found", "message": "nope"}})
    return H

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
    """Seed the registry, then configure cue the way an operator would:
    verified submit capability WITH evidence, adapter_config pointing at
    the (mock) API base URL, a secret_ref, and configured status. The
    production seed itself stays unverified — see the no-fake-health
    test below."""
    monkeypatch.setenv("MANUS_E2E_KEY", KEY)
    # the sandbox egress proxy must not intercept localhost mock traffic
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    for a in SEED_AGENTS:
        reg.register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
    cue = next(a for a in SEED_AGENTS if a["agent_id"] == "cue")
    limits = dict(cue["limits"] or {})
    limits["adapter_config"] = {"agent_task_id": BOUND, "base_url": manus_server.url}
    reg.update_agent(db, "cue", {"limits": limits, "secret_ref": "env:MANUS_E2E_KEY"})
    cap = db.query(AgentCapability).filter_by(agent_id="cue", name="submit").one()
    cap.verified = True
    cap.evidence_url = "https://example.invalid/m2-1d-c-mock-e2e"
    db.commit()
    reg.set_status(db, "cue", "configured")
    return db

# ---------------------------------------------------------------- the loop

def test_coordinator_cue_end_to_end(cue_ready, manus_server):
    coord = Coordinator(cue_ready)  # default TaskService -> registry-driven factory
    out = coord.plan("compute the answer", required_agents=["cue"])
    assert out["status"] == "planned"
    result = coord.run(out["parent_task_id"])
    children = coord.svc.children(out["parent_task_id"])
    assert len(children) == 1
    child = coord.svc.get(children[0].task_id)
    assert child.status == "succeeded"
    assert child.provider_ref == BOUND
    assert child.result and "42" in child.result["summary"]
    assert manus_server.sends == 1  # exactly one external submission
    parent = coord.svc.get(out["parent_task_id"])
    assert parent.status == "succeeded"
    # strict verification semantics survive the loop: a plain agent reply
    # is NOT business verification evidence
    assert result["synthesis"]["provenance"][0]["verification_state"] == "unverified"
    assert result["synthesis"]["verification"]["all_verified"] is False
    # result is persisted, readable from a brand-new session
    from app.db import SessionLocal
    fresh = TaskService(SessionLocal()).get(child.task_id)
    assert fresh.status == "succeeded" and fresh.result["summary"] == child.result["summary"]

def test_polling_continues_until_terminal(cue_ready, manus_server):
    manus_server.finish_after = 5  # remote stays "running" for 4 polls
    coord = Coordinator(cue_ready)
    out = coord.plan("long task", required_agents=["cue"])
    coord.run(out["parent_task_id"])  # 3 poll rounds: still running, NOT failed
    child = coord.svc.get(coord.svc.children(out["parent_task_id"])[0].task_id)
    assert child.status == "running"
    coord.run(out["parent_task_id"])  # re-entry continues polling
    child = coord.svc.get(child.task_id)
    assert child.status == "succeeded"
    assert manus_server.detail_calls >= 5
    assert manus_server.sends == 1

def test_api_formal_path(cue_ready, manus_server):
    from fastapi.testclient import TestClient
    from app.api import app
    from app.worker import process_task
    from app.db import SessionLocal
    client = TestClient(app)
    import os
    H = {"Authorization": "Bearer " + os.environ["ADMIN_BOOTSTRAP_TOKEN"]}
    r = client.post("/tasks", json={"objective": "compute the answer", "agent_id": "cue"}, headers=H)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert process_task(SessionLocal(), tid, "worker-e2e") in ("succeeded", "verifying", "running")
    # drive once more in case a second poll round was needed
    process_task(SessionLocal(), tid, "worker-e2e")
    got = client.get(f"/tasks/{tid}", headers=H)
    assert got.status_code == 200
    body = got.json()
    assert body["status"] == "succeeded"
    assert body["result"] and "42" in body["result"]["summary"]
    db_task = TaskService(SessionLocal()).get(tid)
    assert body["status"] == db_task.status and body["result"] == db_task.result  # API == DB truth
    assert manus_server.sends == 1

def test_adapter_rebuild_recovers_association(cue_ready, manus_server):
    svc1 = TaskService(cue_ready)  # default factory: fresh adapter per call
    t = svc1.create(objective="compute the answer", agent_id="cue")
    tok = svc1.acquire_lease(t.task_id, "proc-1")
    t = svc1.dispatch(t.task_id, "proc-1", tok)
    assert t.status == "running" and t.provider_ref == BOUND
    svc1.release_lease(t.task_id, "proc-1", tok)
    # simulate a process restart: a NEW service (new adapters, new turn
    # store sessions) must recover the association purely from the DB
    from app.db import SessionLocal
    svc2 = TaskService(SessionLocal())
    tok2 = svc2.acquire_lease(t.task_id, "proc-2")
    t = svc2.poll(t.task_id, "proc-2", tok2)
    if t.status == "verifying":
        t = svc2.collect(t.task_id, "proc-2", tok2)
    assert t.status == "succeeded" and "42" in t.result["summary"]
    assert manus_server.sends == 1  # rebuild never resubmits

def test_remote_error_maps_failed(cue_ready, manus_server):
    manus_server.mode = "error"
    coord = Coordinator(cue_ready)
    out = coord.plan("will fail remotely", required_agents=["cue"])
    coord.run(out["parent_task_id"])
    child = coord.svc.get(coord.svc.children(out["parent_task_id"])[0].task_id)
    assert child.status == "failed"
    assert manus_server.sends == 1

def test_stopped_without_evidence_is_not_success(cue_ready, manus_server):
    manus_server.mode = "stop_no_evidence"
    coord = Coordinator(cue_ready)
    out = coord.plan("stops silently", required_agents=["cue"])
    coord.run(out["parent_task_id"])
    child = coord.svc.get(coord.svc.children(out["parent_task_id"])[0].task_id)
    assert child.status != "succeeded"
    assert not (child.result and child.result.get("status") == "succeeded")

def test_send_5xx_outcome_unknown_never_resubmits(cue_ready, manus_server):
    manus_server.mode = "send500"
    svc = TaskService(cue_ready)
    t = svc.create(objective="uncertain delivery", agent_id="cue")
    tok = svc.acquire_lease(t.task_id, "w1")
    t = svc.dispatch(t.task_id, "w1", tok)
    assert t.status == "unknown"
    rec = cue_ready.get(DispatchRecord, t.task_id)
    assert rec.submit_status == "outcome_unknown"
    t = svc.dispatch(t.task_id, "w1", tok)  # duplicate trigger
    assert manus_server.sends == 1  # at-most-once: no resubmission

def test_result_persists_when_later_update_fails(cue_ready, manus_server):
    svc = TaskService(cue_ready)
    t = svc.create(objective="compute the answer", agent_id="cue")
    tok = svc.acquire_lease(t.task_id, "w1")
    svc.dispatch(t.task_id, "w1", tok)
    t = svc.poll(t.task_id, "w1", tok)
    if t.status == "verifying":
        t = svc.collect(t.task_id, "w1", tok)
    assert t.status == "succeeded"
    saved = t.result
    # a later failed write attempt (stale fencing) must not clobber it
    from app.tasks import StaleFencing
    with pytest.raises(StaleFencing):
        svc.note_event(t.task_id, "tamper_attempt", {}, owner="intruder", fencing_token=999)
    after = svc.get(t.task_id)
    assert after.result == saved and after.status == "succeeded"

def test_no_credentials_no_fake_health(db):
    for a in SEED_AGENTS:
        reg.register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
    from app.models import Agent
    cue = db.get(Agent, "cue")
    assert cue.status == "unverified"  # the seed never pretends health
    cap = db.query(AgentCapability).filter_by(agent_id="cue", name="submit").one()
    assert cap.verified is False
    coord = Coordinator(db)
    out = coord.plan("needs cue", required_agents=["cue"])
    assert out["status"] == "blocked"
    assert any("cue" in p for p in out["problems"])
    assert coord.svc.children(out["parent_task_id"]) == []
