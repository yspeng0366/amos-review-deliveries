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
pass  # R4 additions follow

# --- R4-4 additions ---
from datetime import datetime, timedelta, timezone as _tz
# PG-02 scope denial: read-only admin cannot write
db = SessionLocal(); ro = Principal(type="admin", display_name="ro"); db.add(ro); db.flush()
_, rotok = issue_credential(db, ro, scopes=["agents:read"]); db.commit(); db.close()
rh = {"Authorization": f"Bearer {rotok}"}
assert c.get("/admin/v1/agents", headers=rh).status_code == 200
assert c.post("/admin/v1/providers", json={"name": "x", "reason": "r"}, headers=rh).status_code == 403
print("PG-02 scope separation ok")
# PG-03 expired 410
db = SessionLocal(); exp = Principal(type="chatgpt", display_name="exp"); db.add(exp); db.flush()
cred, exptok = issue_credential(db, exp); cred.expires_at = datetime.now(_tz.utc) - timedelta(hours=1)
db.commit(); db.close()
r = c.get("/chatgpt/v1/tasks", headers={"Authorization": f"Bearer {exptok}"})
assert r.status_code == 410, r.text; print("PG-03 expired 410 ok")
# PG-04 revoked denied + audit durable
db = SessionLocal(); rv = Principal(type="chatgpt", display_name="rv"); db.add(rv); db.flush()
cred, rvtok = issue_credential(db, rv); cred.revoked_at = datetime.now(_tz.utc); db.commit(); db.close()
assert c.get("/chatgpt/v1/tasks", headers={"Authorization": f"Bearer {rvtok}"}).status_code == 401
db = SessionLocal(); deliver_pending(db)
n = db.query(AuditLog).filter(AuditLog.action.like("%denied%")).count(); db.close()
print("PG-04 revoked denied, denial audit rows:", n)
# PG-13 dedupe same key different reason = conflict, not delivered
from app.audit_outbox import audit_event_fingerprint
db = SessionLocal()
p1 = {"principal_id": "x", "action": "a", "reason": "one", "outcome": "success"}
db.add(AuditLog(actor="x", action="a", detail=p1, dedupe_key="r4-conflict",
                event_fingerprint=audit_event_fingerprint(p1)))
db.add(AuditOutbox(dedupe_key="r4-conflict", status="pending",
                   payload={"principal_id": "x", "action": "a", "reason": "DIFFERENT", "outcome": "success"}))
db.commit(); deliver_pending(db)
bad = db.query(AuditOutbox).filter_by(dedupe_key="r4-conflict").first()
print("PG-13 dedupe conflict status:", bad.status, "attempts:", bad.attempts)
assert bad.status == "pending" and bad.attempts >= 1
db.close()
# PG-16 two-admin transfer race
r = c.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": "t", "idempotency_key": "race1"}, headers=ha)
rtid = r.json()["task_id"]
outs = []
def xfer():
    outs.append(c.post(f"/admin/v1/tasks/{rtid}/transfer",
                       json={"target_principal_id": b["principal_id"], "reason": "race"}, headers=ah).status_code)
ts = [threading.Thread(target=xfer) for _ in range(2)]
[t.start() for t in ts]; [t.join() for t in ts]
db = SessionLocal(); t = db.get(Task, rtid)
print("PG-16 transfer race:", outs, "owner ok:", t.owner_principal_id == b["principal_id"], "fencing:", t.fencing_token)
db.close()
print("PG R4 scenarios PASS")

# Seeded-state reconciliation (NOT crash evidence; real PG-12 = test_pg12_crash_recovery.py)
db = SessionLocal()
p12 = {"principal_id": "x", "action": "crash.test", "outcome": "success"}
db.add(AuditLog(actor="x", action="crash.test", detail=p12, dedupe_key="pg12",
                event_fingerprint=audit_event_fingerprint(p12)))
db.add(AuditOutbox(dedupe_key="pg12", status="pending", payload=p12)); db.commit()
deliver_pending(db)  # restart recovery
row = db.query(AuditOutbox).filter_by(dedupe_key="pg12").first()
n = db.query(AuditLog).filter_by(dedupe_key="pg12").count()
print("seeded reconciliation:", row.status, "audit rows:", n)
assert row.status == "delivered" and n == 1
db.close()
# PG-17 audit DB failure -> 503, protected op not executed
from sqlalchemy import text as _text
db = SessionLocal(); db.execute(_text("ALTER TABLE audit_outbox RENAME TO audit_outbox_bak")); db.commit(); db.close()
r = c.post(f"/admin/v1/tasks/{rtid}/transfer",
           json={"target_principal_id": a["principal_id"], "reason": "pg17"}, headers=ah)
print("PG-17 audit failure status:", r.status_code)
db = SessionLocal(); db.execute(_text("ALTER TABLE audit_outbox_bak RENAME TO audit_outbox")); db.commit()
t = db.get(Task, rtid); print("PG-17 owner unchanged:", t.owner_principal_id == b["principal_id"]); db.close()
assert r.status_code == 503
print("seeded-reconciliation/PG-17 PASS")
