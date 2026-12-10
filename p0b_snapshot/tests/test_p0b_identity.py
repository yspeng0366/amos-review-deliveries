import os
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ.setdefault("ADMIN_BOOTSTRAP_TOKEN", "test-admin-token-not-a-real-secret")
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from app.api import app
from app.db import SessionLocal
from app.models import Artifact, AuditLog, AuditOutbox, Credential, Task
from app.audit_outbox import deliver_pending

client = TestClient(app)
BOOT = {"x-bootstrap-token": "test-admin-token-not-a-real-secret"}

def setup_admin():
    r = client.post("/admin/v1/bootstrap", headers=BOOT)
    assert r.status_code == 201, r.text
    return r.json()["token"]

def mk(admin_token, typ):
    r = client.post("/admin/v1/principals", json={"type": typ},
                    headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 201, r.text
    return r.json()

def test_bootstrap_once_and_isolation_idor():
    admin = setup_admin()
    assert client.post("/admin/v1/bootstrap", headers=BOOT).status_code == 409
    a, b = mk(admin, "chatgpt"), mk(admin, "chatgpt")
    ha, hb = {"Authorization": f"Bearer {a['token']}"}, {"Authorization": f"Bearer {b['token']}"}
    r = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t", "idempotency_key": "k1"}, headers=ha)
    assert r.status_code == 201 and r.json()["status"] == "queued"
    tid = r.json()["task_id"]
    # replay same owner/key/content; conflict different content
    r2 = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t", "idempotency_key": "k1"}, headers=ha)
    assert r2.json()["task_id"] == tid and r2.json()["idempotent_replay"] is True
    assert client.post("/chatgpt/v1/tasks", json={"objective": "other", "task_type": "t", "idempotency_key": "k1"}, headers=ha).status_code == 409
    # other owner same key: independent, cannot read a's task (IDOR 404)
    rb = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t", "idempotency_key": "k1"}, headers=hb)
    assert rb.status_code == 201 and rb.json()["task_id"] != tid
    for path in [f"/chatgpt/v1/tasks/{tid}", f"/chatgpt/v1/tasks/{tid}/events",
                 f"/chatgpt/v1/tasks/{tid}/result", f"/chatgpt/v1/tasks/{tid}/artifacts"]:
        assert client.get(path, headers=hb).status_code == 404, path
    assert client.post(f"/chatgpt/v1/tasks/{tid}/cancel", headers=hb).status_code == 404
    # body owner injection rejected
    assert client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t", "owner_principal_id": "x"}, headers=ha).status_code == 422
    # artifact inherits task owner
    db = SessionLocal(); db.add(Artifact(task_id=tid, filename="f.txt", sha256="a" * 64)); db.commit(); db.close()
    assert client.get(f"/chatgpt/v1/tasks/{tid}/artifacts", headers=ha).status_code == 200
    assert client.get(f"/chatgpt/v1/tasks/{tid}/artifacts", headers=hb).status_code == 404
    # audit outbox persisted incl. denials, delivery dedupes
    db = SessionLocal()
    assert db.query(AuditOutbox).filter_by(status="pending").count() > 0
    assert any((r.payload or {}).get("outcome") == "denied" for r in db.query(AuditOutbox).all())
    deliver_pending(db); n1 = db.query(AuditLog).count()
    deliver_pending(db); assert db.query(AuditLog).count() == n1
    db.close()

def test_expiry_410_revoke_rotate_admin_create_for():
    admin = setup_admin()
    a = mk(admin, "chatgpt"); ha = {"Authorization": f"Bearer {a['token']}"}
    # admin create-for: effective owner = target, idempotency scoped to target
    body = {"objective": "o", "task_type": "t", "idempotency_key": "adm1",
            "target_owner_principal_id": a["principal_id"]}
    r = client.post("/admin/v1/tasks", json=body, headers={"Authorization": f"Bearer {admin}"})
    assert r.status_code == 201
    assert client.get(f"/chatgpt/v1/tasks/{r.json()['task_id']}", headers=ha).status_code == 200
    # expiry -> 410 credential_expired (CC-01)
    db = SessionLocal()
    cred = db.query(Credential).filter_by(principal_id=a["principal_id"]).first()
    cred.expires_at = datetime.now(timezone.utc) - timedelta(days=1); db.commit(); db.close()
    resp = client.get("/chatgpt/v1/tasks", headers=ha)
    assert resp.status_code == 410
    # rotate: old revoked, new works
    db = SessionLocal(); cid = db.query(Credential).filter_by(principal_id=a["principal_id"]).first().id; db.close()
    rot = client.post(f"/admin/v1/credentials/{cid}/rotate", headers={"Authorization": f"Bearer {admin}"})
    assert rot.status_code == 201
    assert client.get("/chatgpt/v1/tasks", headers={"Authorization": f"Bearer {rot.json()['token']}"}).status_code == 200
    assert client.get("/chatgpt/v1/tasks", headers=ha).status_code == 401
    # invalid token 401, wrong type 403
    assert client.get("/chatgpt/v1/tasks", headers={"Authorization": "Bearer nope"}).status_code == 401
    m = mk(admin, "muse")
    assert client.get("/chatgpt/v1/tasks", headers={"Authorization": f"Bearer {m['token']}"}).status_code == 403

def test_muse_lease_artifact_read():
    admin = setup_admin()
    a, m1, m2 = mk(admin, "chatgpt"), mk(admin, "muse"), mk(admin, "muse")
    ha = {"Authorization": f"Bearer {a['token']}"}
    tid = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t"}, headers=ha).json()["task_id"]
    db = SessionLocal(); t = db.get(Task, tid)
    t.status = "running"; t.lease_owner = m1["principal_id"]; t.lease_id = "lease1"
    t.fencing_token = 3; t.lease_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    db.add(Artifact(task_id=tid, filename="x", sha256="b" * 64)); db.commit(); db.close()
    q = "?lease_id=lease1&fencing_token=3"
    assert client.get(f"/muse/v1/tasks/{tid}/artifacts{q}", headers={"Authorization": f"Bearer {m1['token']}"}).status_code == 200
    # other muse with same lease fields: 404
    assert client.get(f"/muse/v1/tasks/{tid}/artifacts{q}", headers={"Authorization": f"Bearer {m2['token']}"}).status_code == 404
