"""Lane E isolated E2E fixtures R1/R2/R3 (SQLite, in-process).

NOT formal closure: no Gateway, no Cue adapter, no PG. Proves fixture
mechanics only; formal stage-6 needs Gateway+Cue+PG evidence.
"""
import hashlib, os, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from app.api import app
from app.db import SessionLocal
from app.models import Task
from app.storage import LocalStorage
from app import p0c_artifacts

client = TestClient(app, raise_server_exceptions=False)
BOOT = {"x-bootstrap-token": "test-admin-token-not-a-real-secret"}
PNG = b"\x89PNG\r\n\x1a\n" + b"lane-e" * 20
PAST = datetime.now(timezone.utc) - timedelta(seconds=10)

@pytest.fixture()
def env(tmp_path, monkeypatch):
    p0c_artifacts.set_storage_override(LocalStorage(str(tmp_path / "store")))
    monkeypatch.setenv("ARTIFACT_SPOOL_DIR", str(tmp_path / "spool"))
    admin = client.post("/admin/v1/bootstrap", headers=BOOT).json()["token"]
    def mk(t):
        return client.post("/admin/v1/principals", json={"type": t},
                           headers={"Authorization": f"Bearer {admin}"}).json()
    cg, cg2, m1, m2 = mk("chatgpt"), mk("chatgpt"), mk("muse"), mk("muse")
    H = lambda p: {"Authorization": f"Bearer {p['token']}"}
    yield {"cg": cg, "cg2": cg2, "m1": m1, "m2": m2, "H": H}
    p0c_artifacts.set_storage_override(None)

def create(env, idem=None):
    tt = "t-" + uuid.uuid4().hex[:8]
    body = {"objective": "lane-e", "task_type": tt}
    if idem: body["idempotency_key"] = idem
    r = client.post("/chatgpt/v1/tasks", json=body, headers=env["H"](env["cg"]))
    assert r.status_code in (200, 201), r.text
    return r, tt

def claim(env, who, tt):
    return client.post("/muse/v1/tasks/claim", headers=env["H"](who), json={
        "supported_task_types": [tt], "claim_request_id": uuid.uuid4().hex})

def lb(c): return {"lease_id": c["lease_id"], "fencing_token": c["fencing_token"]}

def expire(tid):
    db = SessionLocal(); t = db.get(Task, tid); t.lease_expires_at = PAST
    db.commit(); db.close()

def test_r1_normal_artifact_hash_isolation(env):
    idem = uuid.uuid4().hex
    r, tt = create(env, idem); tid = r.json()["task_id"]
    # idempotent replay with identical body
    body = {"objective": "lane-e", "task_type": tt, "idempotency_key": idem}
    rp = client.post("/chatgpt/v1/tasks", json=body, headers=env["H"](env["cg"]))
    assert rp.status_code in (200,201) and rp.json()["task_id"] == tid
    c = claim(env, env["m1"], tt).json()["tasks"][0]
    assert claim(env, env["m2"], tt).json()["tasks"] == []
    assert client.post(f"/muse/v1/tasks/{tid}/ack", json=lb(c),
                       headers=env["H"](env["m1"])).status_code == 200
    assert client.post(f"/muse/v1/tasks/{tid}/progress", json={**lb(c), "message": "x"},
                       headers=env["H"](env["m1"])).status_code == 202
    aidem = uuid.uuid4().hex
    up = lambda: client.post(f"/muse/v1/tasks/{tid}/artifacts",
        files={"file": ("a.png", PNG, "image/png")},
        data={**{k: str(v) for k, v in lb(c).items()},
              "idempotency_key": aidem, "content_type": "image/png"},
        headers=env["H"](env["m1"]))
    a = up(); assert a.status_code == 201, a.text
    aid = a.json()["artifact_id"]
    assert a.json()["sha256"] == hashlib.sha256(PNG).hexdigest()
    assert up().json()["artifact_id"] == aid
    rr = client.post(f"/muse/v1/tasks/{tid}/result", headers=env["H"](env["m1"]), json={
        "schema_version": "1.0", **lb(c), "execution_id": c["execution_id"],
        "status": "succeeded", "summary": "ok", "artifacts": [aid]})
    assert rr.status_code == 200, rr.text
    d = client.get(f"/chatgpt/v1/artifacts/{aid}/download", headers=env["H"](env["cg"]))
    assert d.status_code == 200 and hashlib.sha256(d.content).hexdigest() == a.json()["sha256"]
    assert client.get(f"/chatgpt/v1/artifacts/{aid}/download",
                      headers=env["H"](env["cg2"])).status_code == 404
    assert client.get(f"/chatgpt/v1/tasks/{tid}",
                      headers=env["H"](env["cg2"])).status_code == 404

def test_r2_cancel_three_states(env):
    # queued
    r, tt = create(env); tid = r.json()["task_id"]
    assert client.post(f"/chatgpt/v1/tasks/{tid}/cancel",
                       headers=env["H"](env["cg"])).status_code == 200
    assert claim(env, env["m1"], tt).json()["tasks"] == []
    assert client.post(f"/chatgpt/v1/tasks/{tid}/cancel",
                       headers=env["H"](env["cg"])).status_code == 409
    # claimed
    r, tt = create(env); tid = r.json()["task_id"]
    c = claim(env, env["m1"], tt).json()["tasks"][0]
    assert client.post(f"/chatgpt/v1/tasks/{tid}/cancel",
                       headers=env["H"](env["cg"])).status_code == 200
    assert client.post(f"/muse/v1/tasks/{tid}/progress", json=lb(c),
                       headers=env["H"](env["m1"])).status_code in (404, 409, 410)
    # running cooperative
    r, tt = create(env); tid = r.json()["task_id"]
    c = claim(env, env["m1"], tt).json()["tasks"][0]
    client.post(f"/muse/v1/tasks/{tid}/ack", json=lb(c), headers=env["H"](env["m1"]))
    rc = client.post(f"/chatgpt/v1/tasks/{tid}/cancel", headers=env["H"](env["cg"]))
    assert rc.status_code == 202 and rc.json()["status"] == "running"
    assert client.post(f"/muse/v1/tasks/{tid}/cancel-ack", json=lb(c),
                       headers=env["H"](env["m1"])).json()["status"] == "cancelled"

def test_r3_crash_takeover_and_expired_410(env):
    r, tt = create(env); tid = r.json()["task_id"]
    c1 = claim(env, env["m1"], tt).json()["tasks"][0]
    client.post(f"/muse/v1/tasks/{tid}/ack", json=lb(c1), headers=env["H"](env["m1"]))
    expire(tid)  # simulated crash: no renew
    c2 = claim(env, env["m2"], tt).json()["tasks"][0]
    assert c2["fencing_token"] > c1["fencing_token"]
    stale = client.post(f"/muse/v1/tasks/{tid}/result", headers=env["H"](env["m1"]), json={
        "schema_version": "1.0", **lb(c1), "execution_id": c1["execution_id"],
        "status": "succeeded", "summary": "stale"})
    assert stale.status_code in (404, 409)
    client.post(f"/muse/v1/tasks/{tid}/ack", json=lb(c2), headers=env["H"](env["m2"]))
    ok = client.post(f"/muse/v1/tasks/{tid}/result", headers=env["H"](env["m2"]), json={
        "schema_version": "1.0", **lb(c2), "execution_id": c2["execution_id"],
        "status": "failed", "summary": "boom", "error": {"code": "boom"}})
    assert ok.status_code == 200
    # expired, not taken over -> 410
    r, tt = create(env); tid = r.json()["task_id"]
    c = claim(env, env["m1"], tt).json()["tasks"][0]
    expire(tid)
    assert client.post(f"/muse/v1/tasks/{tid}/renew", json=lb(c),
                       headers=env["H"](env["m1"])).status_code == 410
