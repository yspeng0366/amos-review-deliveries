"""Lane C: identity rotation, owner isolation, audit fail-closed matrix.

Non-production. SQLite evidence only (PG PARTIAL, CI BLOCKED unchanged).
"""
import os
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ.setdefault("ADMIN_BOOTSTRAP_TOKEN", "test-admin-token-not-a-real-secret")
from fastapi.testclient import TestClient
from app.api import app
from app.db import SessionLocal, engine
from app.models import Artifact, AuditOutbox, Credential, Principal, Task
from app.audit_outbox import AuditUnavailable
import app.p0b_api as p0b

client = TestClient(app, raise_server_exceptions=False)
BOOT = {"x-bootstrap-token": "test-admin-token-not-a-real-secret"}

def setup_admin():
    r = client.post("/admin/v1/bootstrap", headers=BOOT)
    assert r.status_code == 201, r.text
    return r.json()["token"]

def mk(admin, typ):
    r = client.post("/admin/v1/principals", json={"type": typ},
                    headers={"Authorization": f"Bearer {admin}"})
    assert r.status_code == 201, r.text
    return r.json()

def H(tok): return {"Authorization": f"Bearer {tok}"}

def test_rotation_overlap_window_and_scope_preservation():
    admin = setup_admin(); ah = H(admin)
    a = mk(admin, "chatgpt")
    # issue second credential: overlap window, both valid
    r = client.post(f"/admin/v1/principals/{a['principal_id']}/credentials",
                    json={"reason": "rotation overlap"}, headers=ah)
    assert r.status_code == 201, r.text
    new_tok = r.json()["token"]
    assert client.get("/chatgpt/v1/tasks", headers=H(a["token"])).status_code == 200
    assert client.get("/chatgpt/v1/tasks", headers=H(new_tok)).status_code == 200
    # revoke old after cutover: old 401, new still 200
    db = SessionLocal()
    old = db.get(Credential, a["credential_id"]); old_scopes = list(old.scopes or []); db.close()
    assert client.request("DELETE", f"/admin/v1/credentials/{a['credential_id']}",
                          json={"reason": "cutover done"}, headers=ah).status_code == 200
    assert client.get("/chatgpt/v1/tasks", headers=H(a["token"])).status_code == 401
    assert client.get("/chatgpt/v1/tasks", headers=H(new_tok)).status_code == 200
    # rotate preserves scopes and bumps rotation_version
    db = SessionLocal()
    cur = db.query(Credential).filter_by(principal_id=a["principal_id"], revoked_at=None).first()
    cid, ver = cur.id, cur.rotation_version or 1; db.close()
    rot = client.post(f"/admin/v1/credentials/{cid}/rotate",
                      json={"reason": "scheduled rotation"}, headers=ah)
    assert rot.status_code == 201 and rot.json()["rotation_version"] == ver + 1
    db = SessionLocal()
    assert list(db.get(Credential, rot.json()["credential_id"]).scopes or []) == old_scopes
    db.close()
    assert client.get("/chatgpt/v1/tasks", headers=H(new_tok)).status_code == 401
    assert client.get("/chatgpt/v1/tasks", headers=H(rot.json()["token"])).status_code == 200

def test_owner_isolation_list_and_artifact_download():
    admin = setup_admin()
    a, b = mk(admin, "chatgpt"), mk(admin, "chatgpt")
    tid = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t"},
                      headers=H(a["token"])).json()["task_id"]
    db = SessionLocal()
    art = Artifact(task_id=tid, filename="f.txt", sha256="c" * 64)
    db.add(art); db.commit(); aid = art.artifact_id; db.close()
    # list isolation
    la = client.get("/chatgpt/v1/tasks", headers=H(a["token"])).json()["tasks"]
    lb = client.get("/chatgpt/v1/tasks", headers=H(b["token"])).json()["tasks"]
    assert tid in [t["task_id"] for t in la] and tid not in [t["task_id"] for t in lb]
    # artifact metadata/download isolation: other owner 404, nonexistent also 404 (no oracle)
    assert client.get(f"/chatgpt/v1/tasks/{tid}/artifacts/{aid}", headers=H(b["token"])).status_code == 404
    assert client.get(f"/chatgpt/v1/tasks/{tid}/artifacts/nope", headers=H(a["token"])).status_code == 404
    assert client.get("/chatgpt/v1/tasks/nope", headers=H(b["token"])).status_code == 404

def _break_audit(monkeypatch):
    def boom(*args, **kwargs):
        raise AuditUnavailable("audit_unavailable")
    monkeypatch.setattr(p0b, "enqueue", boom)

def test_audit_fail_closed_matrix(monkeypatch):
    admin = setup_admin(); ah = H(admin)
    a, b = mk(admin, "chatgpt"), mk(admin, "chatgpt")
    tid = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t"},
                      headers=H(a["token"])).json()["task_id"]
    db = SessionLocal()
    n_tasks = db.query(Task).count(); n_principals = db.query(Principal).count(); db.close()

    _break_audit(monkeypatch)
    cases = [
        # (request, side-effect check description)
        client.post("/chatgpt/v1/tasks", json={"objective": "x", "task_type": "t"}, headers=H(a["token"])),
        client.post(f"/chatgpt/v1/tasks/{tid}/cancel", headers=H(a["token"])),
        client.post("/admin/v1/principals", json={"type": "muse"}, headers=ah),
        client.post(f"/admin/v1/credentials/{a['credential_id']}/rotate",
                    json={"reason": "r"}, headers=ah),
        client.post(f"/admin/v1/principals/{b['principal_id']}/revoke",
                    json={"reason": "r"}, headers=ah),
        client.post(f"/admin/v1/tasks/{tid}/transfer",
                    json={"target_principal_id": b["principal_id"], "reason": "r"}, headers=ah),
        client.post(f"/admin/v1/tasks/{tid}/cancel", json={"reason": "r"}, headers=ah),
    ]
    for r in cases:
        assert r.status_code == 503, r.text
        assert r.json()["detail"]["code"] == "audit_unavailable"
    monkeypatch.undo()
    # no side effects leaked
    db = SessionLocal()
    assert db.query(Task).count() == n_tasks
    assert db.query(Principal).count() == n_principals
    t = db.get(Task, tid)
    assert t.status == "queued" and t.owner_principal_id == a["principal_id"]
    assert db.get(Principal, b["principal_id"]).status != "revoked"
    assert db.get(Credential, a["credential_id"]).revoked_at is None
    db.close()
    # recovery: same operations succeed once audit is back
    assert client.post(f"/chatgpt/v1/tasks/{tid}/cancel", headers=H(a["token"])).status_code == 200

def test_audit_real_table_failure_rolls_back_create():
    admin = setup_admin()
    a = mk(admin, "chatgpt")
    db = SessionLocal(); n = db.query(Task).count(); db.close()
    AuditOutbox.__table__.drop(bind=engine)
    try:
        r = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t"},
                        headers=H(a["token"]))
        assert r.status_code == 503, r.text
    finally:
        AuditOutbox.__table__.create(bind=engine, checkfirst=True)
    db = SessionLocal()
    assert db.query(Task).count() == n  # side effect rolled back with audit
    db.close()
