import os, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from app.api import app
from app.db import SessionLocal
from app.models import Task, AuditOutbox

client = TestClient(app)
BOOT = {"x-bootstrap-token": "test-admin-token-not-a-real-secret"}

def setup():
    admin = client.post("/admin/v1/bootstrap", headers=BOOT).json()["token"]
    def mk(typ):
        return client.post("/admin/v1/principals", json={"type": typ},
                           headers={"Authorization": f"Bearer {admin}"}).json()
    cg, m1, m2 = mk("chatgpt"), mk("muse"), mk("muse")
    H = lambda p: {"Authorization": f"Bearer {p['token']}"}
    return admin, cg, m1, m2, H

def create(H, cg, objective="o", task_type="t", required=None, deadline=None):
    body = {"objective": objective, "task_type": task_type, "required_agents": required or []}
    if deadline: body["deadline_seconds"] = deadline
    r = client.post("/chatgpt/v1/tasks", json=body, headers=H(cg))
    assert r.status_code == 201, r.text
    return r.json()["task_id"]

def claim(H, m, types=("t",), caps=(), max_tasks=1, rid=None, wait=0):
    return client.post("/muse/v1/tasks/claim", headers=H(m), json={
        "supported_task_types": list(types), "claim_request_id": rid or uuid.uuid4().hex,
        "capabilities": list(caps), "max_tasks": max_tasks, "wait_seconds": wait})

def lease_body(c):
    return {"lease_id": c["lease_id"], "fencing_token": c["fencing_token"]}

def expire(tid, **kw):
    db = SessionLocal(); t = db.get(Task, tid)
    for k, v in kw.items(): setattr(t, k, v)
    db.commit(); db.close()

PAST = datetime.now(timezone.utc) - timedelta(seconds=10)

def test_claim_basic_idempotent_and_validation():
    admin, cg, m1, m2, H = setup()
    tid = create(H, cg)
    assert claim(H, cg).status_code == 403  # chatgpt cannot claim
    assert client.post("/muse/v1/tasks/claim", headers=H(m1), json={
        "supported_task_types": [], "claim_request_id": "x"}).status_code == 422
    assert client.post("/muse/v1/tasks/claim", headers=H(m1), json={
        "supported_task_types": ["t"]}).status_code == 422
    assert claim(H, m1, max_tasks=11).status_code == 422
    rid = uuid.uuid4().hex
    r = claim(H, m1, rid=rid); assert r.status_code == 200, r.text
    c = r.json()["tasks"][0]; assert c["task_id"] == tid and c["fencing_token"] >= 1
    r2 = claim(H, m1, rid=rid)
    assert r2.json()["tasks"][0]["lease_id"] == c["lease_id"]  # replay same
    assert claim(H, m1, rid=rid, max_tasks=2).status_code == 409  # diff params
    assert claim(H, m2).json()["tasks"] == []  # empty
    # NULL task_type not claimable
    tid2 = create(H, cg); expire(tid2, task_type=None)
    assert claim(H, m2).json()["tasks"] == []

def test_capability_no_starvation():
    admin, cg, m1, m2, H = setup()
    a = create(H, cg, required=["agent-x"])
    b = create(H, cg, required=["agent-y"])
    r = claim(H, m1, caps=["agent-y"])
    assert [t["task_id"] for t in r.json()["tasks"]] == [b]
    r2 = claim(H, m2, caps=["agent-x"])
    assert [t["task_id"] for t in r2.json()["tasks"]] == [a]

def test_ack_renew_progress_result_flow_and_matrix():
    admin, cg, m1, m2, H = setup()
    tid = create(H, cg)
    c = claim(H, m1).json()["tasks"][0]; lb = lease_body(c)
    # progress before ack 409; wrong owner 404; wrong fencing 409; extra field 422
    assert client.post(f"/muse/v1/tasks/{tid}/progress", json=lb, headers=H(m1)).status_code == 409
    assert client.post(f"/muse/v1/tasks/{tid}/ack", json=lb, headers=H(m2)).status_code == 404
    assert client.post(f"/muse/v1/tasks/{tid}/ack",
                       json={"lease_id": c["lease_id"], "fencing_token": 999}, headers=H(m1)).status_code == 409
    assert client.post(f"/muse/v1/tasks/{tid}/ack",
                       json={**lb, "execution_id": "x"}, headers=H(m1)).status_code == 422
    assert client.post(f"/muse/v1/tasks/{tid}/ack", json=lb, headers=H(m1)).status_code == 200
    assert client.post(f"/muse/v1/tasks/{tid}/ack", json=lb, headers=H(m1)).status_code == 200  # idempotent
    assert client.post(f"/muse/v1/tasks/{tid}/progress", json={**lb, "message": "hi"}, headers=H(m1)).status_code == 202
    assert client.post(f"/muse/v1/tasks/{tid}/progress", json={**lb, "message": "hi2"}, headers=H(m1)).status_code == 429
    r = client.post(f"/muse/v1/tasks/{tid}/renew", json=lb, headers=H(m1))
    assert r.status_code == 200 and r.json()["lease_expires_at"] >= c["lease_expires_at"]
    # result wrong execution 409, then ok, replay ok, terminal renew 409
    env = {"schema_version": "1.0", **lb, "execution_id": "wrong", "status": "succeeded", "summary": "s"}
    assert client.post(f"/muse/v1/tasks/{tid}/result", json=env, headers=H(m1)).status_code == 409
    env["execution_id"] = c["execution_id"]
    assert client.post(f"/muse/v1/tasks/{tid}/result", json=env, headers=H(m1)).status_code == 200
    assert client.post(f"/muse/v1/tasks/{tid}/result", json=env, headers=H(m1)).json()["idempotent_replay"] is True
    assert client.post(f"/muse/v1/tasks/{tid}/renew", json=lb, headers=H(m1)).status_code == 409
    assert client.get(f"/chatgpt/v1/tasks/{tid}", headers=H(cg)).json()["status"] == "succeeded"

def test_release_replay_and_max_claims():
    admin, cg, m1, m2, H = setup()
    tid = create(H, cg)
    for i in range(4):
        c = claim(H, m1).json()["tasks"][0]
        r = client.post(f"/muse/v1/tasks/{tid}/release", json=lease_body(c), headers=H(m1))
        assert r.json()["status"] == "queued"
        if i == 0:
            # replay returns current status; cross principal 404
            rp = client.post(f"/muse/v1/tasks/{tid}/release", json=lease_body(c), headers=H(m1))
            assert rp.json()["idempotent_replay"] is True and rp.json()["status"] == "queued"
            assert client.post(f"/muse/v1/tasks/{tid}/release", json=lease_body(c), headers=H(m2)).status_code == 404
    c = claim(H, m1).json()["tasks"][0]  # 5th
    r = client.post(f"/muse/v1/tasks/{tid}/release", json=lease_body(c), headers=H(m1))
    assert r.json()["status"] == "failed"
    assert claim(H, m1).json()["tasks"] == []  # no 6th

def test_expiry_reclaim_410_and_deadline():
    admin, cg, m1, m2, H = setup()
    tid = create(H, cg)
    c = claim(H, m1).json()["tasks"][0]
    expire(tid, lease_expires_at=PAST)
    assert client.post(f"/muse/v1/tasks/{tid}/renew", json=lease_body(c), headers=H(m1)).status_code == 410
    c2 = claim(H, m2).json()["tasks"][0]  # reclaimed by adjudicate in claim
    assert c2["fencing_token"] > c["fencing_token"]
    assert client.post(f"/muse/v1/tasks/{tid}/renew", json=lease_body(c), headers=H(m1)).status_code == 404
    tid2 = create(H, cg, deadline=3600)
    expire(tid2, deadline_at=PAST)
    assert client.get(f"/chatgpt/v1/tasks/{tid2}", headers=H(cg)).json()["status"] == "timed_out"

def test_cancel_flow():
    admin, cg, m1, m2, H = setup()
    # queued cancel 200
    t0 = create(H, cg)
    assert client.post(f"/chatgpt/v1/tasks/{t0}/cancel", headers=H(cg)).status_code == 200
    assert client.post(f"/chatgpt/v1/tasks/{t0}/cancel", headers=H(cg)).status_code == 409
    # running cancel 202, renew/progress/release 409, cancel-ack ok + replay
    tid = create(H, cg)
    c = claim(H, m1).json()["tasks"][0]; lb = lease_body(c)
    client.post(f"/muse/v1/tasks/{tid}/ack", json=lb, headers=H(m1))
    assert client.post(f"/muse/v1/tasks/{tid}/cancel-ack", json=lb, headers=H(m1)).status_code == 409
    r = client.post(f"/chatgpt/v1/tasks/{tid}/cancel", headers=H(cg))
    assert r.status_code == 202 and r.json()["status"] == "running"
    assert client.post(f"/muse/v1/tasks/{tid}/renew", json=lb, headers=H(m1)).status_code == 409
    assert client.post(f"/muse/v1/tasks/{tid}/release", json=lb, headers=H(m1)).status_code == 409
    assert client.post(f"/muse/v1/tasks/{tid}/cancel-ack", json=lb, headers=H(m1)).json()["status"] == "cancelled"
    rp = client.post(f"/muse/v1/tasks/{tid}/cancel-ack", json=lb, headers=H(m1))
    assert rp.json()["idempotent_replay"] is True and rp.json()["status"] == "cancelled"

def test_long_poll_and_rate_limit(monkeypatch):
    admin, cg, m1, m2, H = setup()
    import threading, time
    def later():
        time.sleep(1.0); create(H, cg)
    threading.Thread(target=later).start()
    r = claim(H, m1, wait=5)
    assert len(r.json()["tasks"]) == 1
    monkeypatch.setenv("CLAIM_RATE_LIMIT_PER_MIN", "3")
    codes = [claim(H, m2).status_code for _ in range(5)]
    assert 429 in codes

def test_audit_outbox_written():
    admin, cg, m1, m2, H = setup()
    create(H, cg); claim(H, m1); claim(H, m2)
    db = SessionLocal()
    actions = [(r.payload or {}).get("action") for r in db.query(AuditOutbox).all()]
    db.close()
    assert actions.count("task.claim") >= 2
