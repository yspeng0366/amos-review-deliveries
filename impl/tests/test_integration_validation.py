"""Global integration validation (non-production, isolated).

One end-to-end chain across previously lane-PASSed segments:
identity/permission/audit -> Gateway MCP entry (OAuth PKCE, real ASGI
transport into the hub app, no mock hub) -> task hub state machine
(create/claim/ack/progress/artifact/result, cancel, lease-expiry
takeover + 410) -> persistence (SQLite test DB; PG covered separately
by Lane H matrix) -> artifact hash round-trip + owner isolation.

NOT production: no real ChatGPT platform, no Cue/Manus, no deploy.
"""
import base64, hashlib, os, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ.setdefault("AMOS_GATEWAY_WORKERS", "1")
from datetime import datetime, timedelta, timezone
import httpx, pytest
from fastapi.testclient import TestClient
from app.api import app as hub_app
from app.db import SessionLocal
from app.gateway import Gateway
from app.models import Task
from app.storage import LocalStorage
from app import p0c_artifacts

hub = TestClient(hub_app, raise_server_exceptions=False)
BOOT = {"x-bootstrap-token": "test-admin-token-not-a-real-secret"}
PNG = b"\x89PNG\r\n\x1a\n" + b"integration" * 20
PAST = datetime.now(timezone.utc) - timedelta(seconds=10)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    p0c_artifacts.set_storage_override(LocalStorage(str(tmp_path / "store")))
    monkeypatch.setenv("ARTIFACT_SPOOL_DIR", str(tmp_path / "spool"))
    admin = hub.post("/admin/v1/bootstrap", headers=BOOT).json()["token"]
    def mk(t):
        return hub.post("/admin/v1/principals", json={"type": t},
                        headers={"Authorization": f"Bearer {admin}"}).json()
    cg, cg2, m1, m2 = mk("chatgpt"), mk("chatgpt"), mk("muse"), mk("muse")
    # Gateway with REAL transport into the hub ASGI app (no mock hub):
    # OAuth subject chatgpt-1 maps to the cg principal token.
    gw = Gateway(hub_base="http://hub.test",
                 transport=httpx.ASGITransport(app=hub_app),
                 subject_map={"chatgpt-1": {"hub_principal_id": cg.get("id", "cg"),
                                             "hub_token": cg["token"]}},
                 lock_path=str(tmp_path / "gw.lock"))
    gc = TestClient(gw.app, raise_server_exceptions=False)
    yield {"admin": admin, "cg": cg, "cg2": cg2, "m1": m1, "m2": m2,
           "gw": gw, "gc": gc,
           "H": lambda p: {"Authorization": f"Bearer {p['token']}"}}
    p0c_artifacts.set_storage_override(None)


def gw_token(env):
    v = "verifier-1234567890"
    ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    code = env["gw"].issue_code("c1", "https://cb.example/cb", ch, env["gw"].resource)
    return env["gw"].exchange(code, v, "https://cb.example/cb",
                               env["gw"].resource, "c1")["access_token"]


def rpc(env, tok, method, params=None, sess=None):
    h = {"Authorization": f"Bearer {tok}"}
    if sess:
        h.update({"Mcp-Session-Id": sess, "MCP-Protocol-Version": "2025-06-18"})
    return env["gc"].post("/mcp", headers=h,
                          json={"jsonrpc": "2.0", "id": 1, "method": method,
                                "params": params or {}})


def gw_session(env, tok):
    r = rpc(env, tok, "initialize", {"protocolVersion": "2025-06-18"})
    assert r.status_code == 200, r.text
    return r.headers["mcp-session-id"]


def claim(env, who, tt):
    return hub.post("/muse/v1/tasks/claim", headers=env["H"](who), json={
        "supported_task_types": [tt], "claim_request_id": uuid.uuid4().hex})


def lb(c):
    return {"lease_id": c["lease_id"], "fencing_token": c["fencing_token"]}


def test_full_chain_gateway_to_hub_to_artifact(env):
    # --- identity / permission negatives ---
    assert hub.get("/chatgpt/v1/tasks/nope").status_code in (401, 403)
    assert hub.post("/chatgpt/v1/tasks", json={"objective": "x", "task_type": "t"},
                    headers=env["H"](env["m1"])).status_code in (401, 403)
    # --- Gateway entry: OAuth token + session + tool whitelist ---
    tok = gw_token(env)
    assert rpc(env, "bad-token", "tools/list").status_code == 401
    sess = gw_session(env, tok)
    tools = rpc(env, tok, "tools/list", sess=sess).json()["result"]["tools"]
    assert len(tools) == 7
    # --- create task THROUGH Gateway into real hub ---
    tt = "t-" + uuid.uuid4().hex[:8]
    r = rpc(env, tok, "tools/call",
            {"name": "amos_create_task",
             "arguments": {"objective": "integration", "task_type": tt}},
            sess=sess).json()["result"]
    assert r["status"] in (200, 201), r
    tid = r["structuredContent"]["task_id"]
    # --- hub state machine: claim/ack/progress/artifact/result ---
    c = claim(env, env["m1"], tt).json()["tasks"][0]
    assert claim(env, env["m2"], tt).json()["tasks"] == []
    assert hub.post(f"/muse/v1/tasks/{tid}/ack", json=lb(c),
                    headers=env["H"](env["m1"])).status_code == 200
    assert hub.post(f"/muse/v1/tasks/{tid}/progress",
                    json={**lb(c), "message": "working"},
                    headers=env["H"](env["m1"])).status_code == 202
    aidem = uuid.uuid4().hex
    up = hub.post(f"/muse/v1/tasks/{tid}/artifacts",
                  files={"file": ("a.png", PNG, "image/png")},
                  data={**{k: str(v) for k, v in lb(c).items()},
                        "idempotency_key": aidem, "content_type": "image/png"},
                  headers=env["H"](env["m1"]))
    assert up.status_code == 201, up.text
    aid = up.json()["artifact_id"]
    assert up.json()["sha256"] == hashlib.sha256(PNG).hexdigest()
    rr = hub.post(f"/muse/v1/tasks/{tid}/result", headers=env["H"](env["m1"]),
                  json={"schema_version": "1.0", **lb(c),
                        "execution_id": c["execution_id"], "status": "succeeded",
                        "summary": "ok", "artifacts": [aid]})
    assert rr.status_code == 200, rr.text
    # --- read back THROUGH Gateway: task, result, artifact download ---
    got = rpc(env, tok, "tools/call",
              {"name": "amos_get_task", "arguments": {"task_id": tid}},
              sess=sess).json()["result"]
    assert got["status"] == 200, got
    dl = rpc(env, tok, "tools/call",
             {"name": "amos_download_artifact", "arguments": {"artifact_id": aid}},
             sess=sess).json()["result"]
    assert dl["status"] == 200, dl
    assert dl["structuredContent"]["sha256"] == hashlib.sha256(PNG).hexdigest()
    # owner isolation: other chatgpt principal cannot see task/artifact
    assert hub.get(f"/chatgpt/v1/tasks/{tid}",
                   headers=env["H"](env["cg2"])).status_code == 404
    assert hub.get(f"/chatgpt/v1/artifacts/{aid}/download",
                   headers=env["H"](env["cg2"])).status_code == 404
    # --- audit trail exists for admin ---
    au = hub.get("/admin/v1/audit-logs",
                 headers={"Authorization": f"Bearer {env['admin']}"})
    assert au.status_code == 200 and len(au.json()["audit_logs"]) > 0


def test_cancel_and_lease_expiry_paths(env):
    # queued cancel -> terminal, repeat cancel 409
    tt = "t-" + uuid.uuid4().hex[:8]
    tid = hub.post("/chatgpt/v1/tasks", json={"objective": "x", "task_type": tt},
                   headers=env["H"](env["cg"])).json()["task_id"]
    assert hub.post(f"/chatgpt/v1/tasks/{tid}/cancel",
                    headers=env["H"](env["cg"])).status_code == 200
    assert hub.post(f"/chatgpt/v1/tasks/{tid}/cancel",
                    headers=env["H"](env["cg"])).status_code == 409
    # running cancel -> 202 stays running -> cancel-ack -> cancelled
    tt = "t-" + uuid.uuid4().hex[:8]
    tid = hub.post("/chatgpt/v1/tasks", json={"objective": "x", "task_type": tt},
                   headers=env["H"](env["cg"])).json()["task_id"]
    c = claim(env, env["m1"], tt).json()["tasks"][0]
    hub.post(f"/muse/v1/tasks/{tid}/ack", json=lb(c), headers=env["H"](env["m1"]))
    rc = hub.post(f"/chatgpt/v1/tasks/{tid}/cancel", headers=env["H"](env["cg"]))
    assert rc.status_code == 202 and rc.json()["status"] == "running"
    assert hub.post(f"/muse/v1/tasks/{tid}/cancel-ack", json=lb(c),
                    headers=env["H"](env["m1"])).json()["status"] == "cancelled"
    # lease expiry takeover: fencing increases, stale worker refused
    tt = "t-" + uuid.uuid4().hex[:8]
    tid = hub.post("/chatgpt/v1/tasks", json={"objective": "x", "task_type": tt},
                   headers=env["H"](env["cg"])).json()["task_id"]
    c1 = claim(env, env["m1"], tt).json()["tasks"][0]
    hub.post(f"/muse/v1/tasks/{tid}/ack", json=lb(c1), headers=env["H"](env["m1"]))
    db = SessionLocal(); t = db.get(Task, tid); t.lease_expires_at = PAST
    db.commit(); db.close()
    c2 = claim(env, env["m2"], tt).json()["tasks"][0]
    assert c2["fencing_token"] > c1["fencing_token"]
    stale = hub.post(f"/muse/v1/tasks/{tid}/result", headers=env["H"](env["m1"]),
                     json={"schema_version": "1.0", **lb(c1),
                           "execution_id": c1["execution_id"],
                           "status": "succeeded", "summary": "stale"})
    assert stale.status_code in (404, 409)
    # expired lease renew -> 410 credential_expired semantics
    tt = "t-" + uuid.uuid4().hex[:8]
    tid = hub.post("/chatgpt/v1/tasks", json={"objective": "x", "task_type": tt},
                   headers=env["H"](env["cg"])).json()["task_id"]
    c = claim(env, env["m1"], tt).json()["tasks"][0]
    db = SessionLocal(); t = db.get(Task, tid); t.lease_expires_at = PAST
    db.commit(); db.close()
    assert hub.post(f"/muse/v1/tasks/{tid}/renew", json=lb(c),
                    headers=env["H"](env["m1"])).status_code == 410
