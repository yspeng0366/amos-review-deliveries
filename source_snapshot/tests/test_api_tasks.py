"""API integration tests for the full-project endpoints: tasks,
artifacts, coordinator, audit, admin UI. Auth required everywhere except
/health, /ready and the /admin page shell (which calls the authed API)."""
from fastapi.testclient import TestClient
from app.api import app

client = TestClient(app)
H = {"Authorization": "Bearer test-admin-token-not-a-real-secret"}

def _manual_agent():
    r = client.post("/agents", json={"agent_id": "api-manual", "display_name": "Manual",
                                     "provider": "Co", "adapter_type": "manual_handoff"}, headers=H)
    assert r.status_code in (201, 400)  # 400 = already registered in this DB

def test_task_endpoints_require_auth():
    assert client.get("/tasks").status_code == 401
    assert client.post("/tasks", json={"objective": "x"}).status_code == 401
    assert client.get("/audit").status_code == 401

def test_task_flow_with_manual_agent():
    _manual_agent()
    r = client.post("/tasks", json={"objective": "ask a human", "agent_id": "api-manual"}, headers=H)
    assert r.status_code == 201
    tid = r.json()["id"]
    assert client.get(f"/tasks/{tid}", headers=H).json()["status"] == "draft"
    r = client.post(f"/tasks/{tid}/dispatch", headers=H)
    assert r.json()["status"] == "waiting_user"  # manual handoff waits for the human
    ev = client.get(f"/tasks/{tid}/events", headers=H).json()
    assert any(e["event_type"] == "submitted" for e in ev)
    r = client.post(f"/tasks/{tid}/cancel", headers=H)
    assert r.json()["status"] == "cancelled"
    assert client.get("/tasks/nope", headers=H).status_code == 404

def test_task_idempotency_over_http():
    _manual_agent()
    body = {"objective": "once only", "agent_id": "api-manual", "idempotency_key": "http-key-1"}
    a = client.post("/tasks", json=body, headers=H).json()
    b = client.post("/tasks", json=body, headers=H).json()
    assert a["id"] == b["id"]

def test_artifact_upload_download_verify():
    r = client.post("/artifacts", files={"file": ("hello.txt", b"artifact-bytes", "text/plain")}, headers=H)
    assert r.status_code == 201
    art = r.json()
    assert art["verification_status"] == "verified" and art["size_bytes"] == 14
    d = client.get(f"/artifacts/{art['id']}/download", headers=H)
    assert d.content == b"artifact-bytes"
    v = client.post(f"/artifacts/{art['id']}/verify", headers=H)
    assert v.json()["verification_status"] == "verified"
    r2 = client.post("/artifacts/discovered", json={"filename": "ext.pdf", "media_type": "application/pdf"}, headers=H)
    assert r2.json()["verification_status"] == "discovered_unverified" and r2.json()["sha256"] is None
    assert client.get(f"/artifacts/{r2.json()['id']}/download", headers=H).status_code == 409

def test_coordinator_endpoints():
    blocked = client.get("/coordinator/blocked", headers=H).json()["blocked_agents"]
    assert set(blocked) == {"today", "hark", "xiaodou"}
    r = client.post("/coordinator/plan", json={"objective": "use hark", "required_agents": ["hark"]}, headers=H)
    assert r.json()["status"] == "blocked"

def test_audit_and_admin():
    _manual_agent()
    rows = client.get("/audit", headers=H).json()
    assert any(r["action"] == "agent.register" for r in rows)
    page = client.get("/admin")
    assert page.status_code == 200 and "AMOS" in page.text
