"""Real PostgreSQL business scenarios, run as subprocess with DATABASE_URL=PG."""
import os, threading
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper")
os.environ.setdefault("ADMIN_BOOTSTRAP_TOKEN", "test-bootstrap")
from fastapi.testclient import TestClient
from app.api import app
from app.db import SessionLocal, engine
assert engine.dialect.name == "postgresql", engine.dialect.name
print("dialect: postgresql")
c = TestClient(app)
# PG-09 bootstrap concurrency: two threads, exactly one 201
results = []
def boot(): results.append(c.post("/admin/v1/bootstrap", headers={"x-bootstrap-token": "test-bootstrap"}).status_code)
ts = [threading.Thread(target=boot) for _ in range(2)]
[t.start() for t in ts]; [t.join() for t in ts]
print("PG-09 bootstrap concurrency:", sorted(results)); assert sorted(results) == [201, 409], results
# need admin token: bootstrap winner token unknown across threads; create via DB seed instead
from app.models import Principal, Credential, Task, AuditOutbox, AuditLog
from app.principal_auth import issue_credential, DEFAULT_SCOPES
db = SessionLocal()
admin = Principal(type="admin", display_name="pg-admin"); db.add(admin); db.flush()
_, atok = issue_credential(db, admin); admin_id = admin.id; db.commit(); db.close()
ah = {"Authorization": f"Bearer {atok}"}
def mk(typ):
    r = c.post("/admin/v1/principals", json={"type": typ}, headers=ah); assert r.status_code == 201, r.text
    return r.json()
a, b, m = mk("chatgpt"), mk("chatgpt"), mk("muse")  # PG-01
ha, hb = {"Authorization": f"Bearer {a['token']}"}, {"Authorization": f"Bearer {b['token']}"}
r = c.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t", "idempotency_key": "pg1"}, headers=ha)
assert r.status_code == 201; tid = r.json()["task_id"]
for path in [f"/chatgpt/v1/tasks/{tid}", f"/chatgpt/v1/tasks/{tid}/events",
             f"/chatgpt/v1/tasks/{tid}/result", f"/chatgpt/v1/tasks/{tid}/artifacts"]:
    assert c.get(path, headers=hb).status_code == 404, path  # PG-05..08 IDOR
print("PG-01/05/06/07/08 identity+IDOR ok")
# PG-10 idempotency concurrency
outs = []
def create(): outs.append(c.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t", "idempotency_key": "pgc"}, headers=ha).json().get("task_id"))
ts = [threading.Thread(target=create) for _ in range(4)]
[t.start() for t in ts]; [t.join() for t in ts]
assert len(set(outs)) == 1, outs; print("PG-10 idempotency concurrency ok", outs)
# PG-14/15 transfer + fencing
from datetime import datetime, timedelta, timezone
db = SessionLocal(); t = db.get(Task, tid)
t.status = "running"; t.lease_owner = m["principal_id"]; t.lease_id = "L"; t.fencing_token = 2
t.lease_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5); db.commit(); db.close()
r = c.post(f"/admin/v1/tasks/{tid}/transfer", json={"target_principal_id": b["principal_id"], "reason": "r"}, headers=ah)
assert r.status_code == 200 and r.json()["fencing_token"] == 3, r.text
assert c.get(f"/muse/v1/tasks/{tid}/artifacts?lease_id=L&fencing_token=2",
             headers={"Authorization": f"Bearer {m['token']}"}).status_code == 404
print("PG-14/15 transfer+fencing ok")
# PG-11/13 outbox concurrent deliver + dedupe conflict
from app.audit_outbox import deliver_pending, enqueue
db = SessionLocal()
class C: principal_id = admin_id; principal_type = "admin"; correlation_id = "pg"
for i in range(10): enqueue(db, C(), "pg.test", "task", str(i))
db.commit(); db.close()
def deliver():
    d = SessionLocal(); deliver_pending(d, 50); d.close()
ts = [threading.Thread(target=deliver) for _ in range(3)]
[t.start() for t in ts]; [t.join() for t in ts]
db = SessionLocal()
n = db.query(AuditLog).filter_by(action="pg.test").count()
print("PG-11 outbox concurrent delivered:", n); assert n == 10, n
db.close()
print("PG scenarios PASS")
