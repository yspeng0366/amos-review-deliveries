from fastapi.testclient import TestClient
from app.api import app

client = TestClient(app)
H = {"Authorization": "Bearer test-admin-token-not-a-real-secret"}
FULL_RESULT = {"status": "succeeded", "summary": "ok", "artifacts": [], "evidence": [], "completed_at": "2026-12-10T00:00:00Z"}

def test_health_ready():
    # health/ready stay public
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").json()["status"] == "ready"

def test_agent_crud_over_http():
    r = client.post("/agents", json={"agent_id": "api-agent", "display_name": "API", "provider": "Co"}, headers=H)
    assert r.status_code == 201 and r.json()["status"] == "unverified"
    assert client.get("/agents/api-agent", headers=H).json()["display_name"] == "API"
    r = client.patch("/agents/api-agent", json={"display_name": "API2"}, headers=H)
    assert r.json()["display_name"] == "API2" and r.json()["revision"] == 2
    assert client.post("/agents/api-agent/disable", headers=H).json()["status"] == "disabled"
    assert client.get("/agents?status=disabled", headers=H).json()[0]["agent_id"] == "api-agent"
    assert client.post("/agents/api-agent/revoke", headers=H).json()["status"] == "revoked"
    assert client.get("/agents/nope", headers=H).status_code == 404

def test_mock_endpoints():
    r = client.post("/adapters/mock/submit", json={"task_id": "t-9", "objective": "hello"}, headers=H)
    ref = r.json()["provider_ref"]
    assert client.get(f"/adapters/mock/status/{ref}", headers=H).json()["status"] == "succeeded"
    assert client.get(f"/adapters/mock/result/{ref}", headers=H).json()["summary"].startswith("Mock result")

def test_manual_endpoints():
    r = client.post("/adapters/manual/submit", json={"task_id": "t-10", "objective": "ask cue", "agent_id": "cue"}, headers=H)
    ref = r.json()["provider_ref"]
    assert "Agent: cue" in r.json()["task_card"]
    assert client.get(f"/adapters/manual/status/{ref}", headers=H).json()["status"] == "waiting_user"
    client.post(f"/adapters/manual/result/{ref}", json=FULL_RESULT, headers=H)
    assert client.get(f"/adapters/manual/result/{ref}", headers=H).json()["summary"] == "ok"
