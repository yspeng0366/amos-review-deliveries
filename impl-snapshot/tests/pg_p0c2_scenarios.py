"""P0-C2 PG scenarios PG-26..: real PG16, dual-process HTTP races."""
import os, signal, subprocess, sys, time, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ.setdefault("LONG_POLL_GLOBAL_MAX", "4")
from datetime import datetime, timedelta, timezone
from app.db import SessionLocal, engine
from app.models import Task, Principal, Artifact, ArtifactReclaimOp, AuditOutbox
from app.principal_auth import issue_credential
from app.storage import LocalStorage
from app.reclaim import run_reclaim, claim_op, heartbeat, settle_op
from sqlalchemy.exc import IntegrityError

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 200
STORE = os.environ["AMOS_ARTIFACT_DIR"]

def spawn(code, env_extra=None):
    env = {**os.environ, **(env_extra or {})}
    return subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env)

def main():
    assert engine.dialect.name == "postgresql"
    db = SessionLocal()
    cg = Principal(type="chatgpt"); muse = Principal(type="muse")
    db.add_all([cg, muse]); db.flush()
    _, ctok = issue_credential(db, cg); _, mtok = issue_credential(db, muse)
    db.commit()
    from fastapi.testclient import TestClient
    from app.api import app
    def mk_running():
        tt = "t-" + uuid.uuid4().hex[:8]
        t = Task(objective="o", status="queued", task_type=tt, payload={"task_type": tt},
                 owner_principal_id=cg.id)
        db.add(t); db.commit(); tid = t.task_id
        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.post("/muse/v1/tasks/claim", headers={"Authorization": f"Bearer {mtok}"},
                       json={"supported_task_types": [tt], "claim_request_id": uuid.uuid4().hex})
            cl = r.json()["tasks"][0]
            c.post(f"/muse/v1/tasks/{tid}/ack", headers={"Authorization": f"Bearer {mtok}"},
                   json={"lease_id": cl["lease_id"], "fencing_token": cl["fencing_token"]})
        return tid, cl
    def upload_code(tid, cl, idem, data_expr, go):
        return f"""
import os, time
os.environ.setdefault("AMOS_PEPPER_V1","test-pepper-not-a-real-secret")
while not os.path.exists("{go}"): time.sleep(0.02)
from fastapi.testclient import TestClient
from app.api import app
data = {data_expr}
with TestClient(app, raise_server_exceptions=False) as c:
    r = c.post("/muse/v1/tasks/{tid}/artifacts",
        files={{"file": ("a.png", data, "image/png")}},
        data={{"lease_id": "{cl['lease_id']}", "fencing_token": "{cl['fencing_token']}",
               "idempotency_key": "{idem}", "content_type": "image/png"}},
        headers={{"Authorization": "Bearer {mtok}"}})
    print(r.status_code, r.json().get("artifact_id"))
"""
    # PG-26 concurrent same key same SHA: one 201 one 200 same id, one row
    tid, cl = mk_running(); idem = uuid.uuid4().hex; go = f"/tmp/pgc2_go_{uuid.uuid4().hex}"
    procs = [spawn(upload_code(tid, cl, idem, repr(PNG), go)) for _ in range(2)]
    time.sleep(2); open(go, "w").write("go")
    outs = [p.communicate(timeout=90)[0].strip().splitlines()[-1] for p in procs]
    codes = sorted(int(o.split()[0]) for o in outs)
    ids = {o.split()[1] for o in outs}
    assert codes == [200, 201] and len(ids) == 1, outs
    db.expire_all()
    assert db.query(Artifact).filter_by(task_id=tid, idempotency_key=idem).count() == 1
    db.rollback()
    print("PG-26 concurrent same-key same-SHA one 201/one 200 same artifact: PASS", outs)
    # PG-27 concurrent same key diff SHA: one 201 one 409
    tid, cl = mk_running(); idem = uuid.uuid4().hex; go = f"/tmp/pgc2_go_{uuid.uuid4().hex}"
    procs = [spawn(upload_code(tid, cl, idem, repr(PNG), go)),
             spawn(upload_code(tid, cl, idem, repr(PNG + b"y"), go))]
    time.sleep(2); open(go, "w").write("go")
    outs = [p.communicate(timeout=90)[0].strip().splitlines()[-1] for p in procs]
    codes = sorted(int(o.split()[0]) for o in outs)
    assert codes == [201, 409], outs
    db.expire_all()
    assert db.query(Artifact).filter_by(task_id=tid, idempotency_key=idem).count() == 1
    db.rollback()
    print("PG-27 concurrent same-key diff-SHA one 201/one 409: PASS", outs)
    # PG-28 cancel committed first -> upload 409 no bytes; upload first -> cancel 202
    with TestClient(app, raise_server_exceptions=False) as c:
        tid, cl = mk_running()
        r = c.post(f"/chatgpt/v1/tasks/{tid}/cancel", headers={"Authorization": f"Bearer {ctok}"})
        assert r.status_code == 202
        r = c.post(f"/muse/v1/tasks/{tid}/artifacts",
                   files={"file": ("a.png", PNG, "image/png")},
                   data={"lease_id": cl["lease_id"], "fencing_token": str(cl["fencing_token"]),
                         "idempotency_key": uuid.uuid4().hex, "content_type": "image/png"},
                   headers={"Authorization": f"Bearer {mtok}"})
        assert r.status_code == 409, r.text
        tid, cl = mk_running()
        r = c.post(f"/muse/v1/tasks/{tid}/artifacts",
                   files={"file": ("a.png", PNG, "image/png")},
                   data={"lease_id": cl["lease_id"], "fencing_token": str(cl["fencing_token"]),
                         "idempotency_key": uuid.uuid4().hex, "content_type": "image/png"},
                   headers={"Authorization": f"Bearer {mtok}"})
        assert r.status_code == 201, r.text
        r = c.post(f"/chatgpt/v1/tasks/{tid}/cancel", headers={"Authorization": f"Bearer {ctok}"})
        assert r.status_code == 202
    print("PG-28 upload vs cancel both orders: PASS")
    # PG-29 reclaim R11 TRUE dual-OS-process fencing (C2-I4): worker A
    # process claims, pauses past lease expiry (barrier files), resumes:
    # heartbeat + all three result transitions rowcount=0, no audit;
    # worker B process then takes over generation+1 and completes with
    # exactly one result audit. Second round: B takes over first, then
    # A's late heartbeat/settle are discarded.
    import json as _json
    def worker_code(op_id, worker, lease, ready, go, mode):
        return f"""
import os, json, time
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
from app.db import SessionLocal
from app.reclaim import claim_op, heartbeat, settle_op
db = SessionLocal()
out = {{}}
if "{mode}" == "claim_pause_resume":
    gen = claim_op(db, "{op_id}", "{worker}", lease_seconds={lease})
    out["gen"] = gen
    open("{ready}", "w").write(str(gen))
    while not os.path.exists("{go}"): time.sleep(0.02)
    out["heartbeat"] = heartbeat(db, "{op_id}", "{worker}", gen)
    out["settles"] = [settle_op(db, "{op_id}", "{worker}", gen, st)
                      for st in ("completed", "retryable", "cancelled_ref_found")]
elif "{mode}" == "claim_settle":
    gen = claim_op(db, "{op_id}", "{worker}", lease_seconds={lease})
    out["gen"] = gen
    out["settle"] = settle_op(db, "{op_id}", "{worker}", gen, "completed") if gen else None
print("WORKER_RESULT", json.dumps(out))
"""
    def run_worker(op_id, worker, lease, mode, ready=None, go=None):
        proc = spawn(worker_code(op_id, worker, lease, ready or "", go or "", mode))
        return proc
    def finish(proc):
        out, err = proc.communicate(timeout=90)
        assert proc.returncode == 0, (out, err)
        line = [l for l in out.splitlines() if l.startswith("WORKER_RESULT")][-1]
        return _json.loads(line.split(" ", 1)[1])
    def wait_file(path):
        for _ in range(250):
            if os.path.exists(path): return
            time.sleep(0.1)
        raise AssertionError(f"barrier {path} not reached")
    def completed_audits(op_id):
        db.expire_all()
        n = len([o for o in db.query(AuditOutbox).all()
                 if (o.payload or {}).get("action") == "artifact.orphan_reclaim.completed"
                 and (o.payload or {}).get("resource_id") == op_id])
        db.rollback(); return n
    # round 1: A expires, B not yet claimed, A resumes first
    op = ArtifactReclaimOp(op_type="object_delete", storage_key="x/y", status="pending")
    db.add(op); db.commit(); op_id = op.op_id
    ready, go = f"/tmp/pgc2_a_ready_{uuid.uuid4().hex}", f"/tmp/pgc2_a_go_{uuid.uuid4().hex}"
    pa = run_worker(op_id, "workerA", 2, "claim_pause_resume", ready, go)
    wait_file(ready); assert open(ready).read() == "1"
    time.sleep(2.6)  # DB clock_timestamp() passes claim_expires_at
    open(go, "w").write("go")
    ra = finish(pa)
    assert ra == {"gen": 1, "heartbeat": 0, "settles": [0, 0, 0]}, ra
    db.expire_all(); o = db.get(ArtifactReclaimOp, op_id)
    assert o.status == "pending" and o.claim_generation == 1; db.rollback()
    assert completed_audits(op_id) == 0
    rb = finish(run_worker(op_id, "workerB", 60, "claim_settle"))
    assert rb == {"gen": 2, "settle": 1}, rb
    assert completed_audits(op_id) == 1
    print("PG-29a dual-process: A expired heartbeat/3 settles rowcount=0 no audit,"
          " B gen+1 completes exactly one audit: PASS", ra, rb)
    # round 2: B takes over + completes before A resumes (late A discarded)
    op = ArtifactReclaimOp(op_type="object_delete", storage_key="x/z", status="pending")
    db.add(op); db.commit(); op_id = op.op_id
    ready, go = f"/tmp/pgc2_a_ready_{uuid.uuid4().hex}", f"/tmp/pgc2_a_go_{uuid.uuid4().hex}"
    pa = run_worker(op_id, "workerA", 2, "claim_pause_resume", ready, go)
    wait_file(ready)
    time.sleep(2.6)
    rb = finish(run_worker(op_id, "workerB", 60, "claim_settle"))
    assert rb == {"gen": 2, "settle": 1}, rb
    open(go, "w").write("go")
    ra = finish(pa)
    assert ra == {"gen": 1, "heartbeat": 0, "settles": [0, 0, 0]}, ra
    assert completed_audits(op_id) == 1
    db.expire_all(); o = db.get(ArtifactReclaimOp, op_id)
    assert o.status == "completed" and o.claimed_by == "workerB"; db.rollback()
    print("PG-29b dual-process: B takeover first, A late heartbeat/settles"
          " discarded, exactly one audit: PASS", ra, rb)
    # PG-30 partial unique index negative + NULL keys coexist
    tid, cl = mk_running()
    a1 = Artifact(task_id=tid, filename="a", idempotency_key="dup")
    db.add(a1); db.commit()
    db.add(Artifact(task_id=tid, filename="b", idempotency_key="dup"))
    try:
        db.commit(); raise AssertionError("dup key accepted")
    except IntegrityError:
        db.rollback()
    db.add_all([Artifact(task_id=tid, filename="c"), Artifact(task_id=tid, filename="d")])
    db.commit()
    print("PG-30 partial unique index rejects dup, NULL keys coexist: PASS")
    # PG-31 crash orphan: child upload killed after put before commit, reclaim deletes
    tid, cl = mk_running()
    barrier = f"/tmp/pgc2_barrier_{uuid.uuid4().hex}"
    code = upload_code(tid, cl, uuid.uuid4().hex, repr(PNG), "/dev/null")
    # remove go-wait
    code = code.replace('while not os.path.exists("/dev/null"): time.sleep(0.02)', "")
    p = spawn(code, {"AMOS_TEST_UPLOAD_BARRIER_FILE": barrier})
    for _ in range(100):
        if os.path.exists(barrier): break
        time.sleep(0.2)
    assert os.path.exists(barrier), "barrier not reached"
    key = open(barrier).read()
    p.send_signal(signal.SIGKILL); p.wait(timeout=10)
    assert p.returncode == -9
    st = LocalStorage(STORE)
    assert st.exists(key)
    db.expire_all()
    assert db.query(Artifact).filter_by(storage_key=key).count() == 0
    db.rollback()
    # age the orphan
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    os.utime(st._path(key), (old.timestamp(), old.timestamp()))
    rep = run_reclaim(db, st, min_age_seconds=3600)
    assert not st.exists(key), rep
    print("PG-31 SIGKILL after put pre-commit orphan reclaimed exactly: PASS", rep)
    # PG-32 50MB real HTTP upload + constants
    from app import p0c_artifacts as pa
    assert (pa.RECEIVE_DEADLINE, pa.IDLE_TIMEOUT, pa.TOTAL_DEADLINE, pa.PROCESS_BUDGET, pa.SEND_DEADLINE) == (120, 15, 150, 10, 120)
    tid, cl = mk_running()
    big = b"\x89PNG\r\n\x1a\n" + b"y" * (50 * 1024 * 1024 - 8)
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post(f"/muse/v1/tasks/{tid}/artifacts",
                   files={"file": ("big.png", big, "image/png")},
                   data={"lease_id": cl["lease_id"], "fencing_token": str(cl["fencing_token"]),
                         "idempotency_key": uuid.uuid4().hex, "content_type": "image/png"},
                   headers={"Authorization": f"Bearer {mtok}"})
        assert r.status_code == 201 and r.json()["size_bytes"] == len(big), r.text[:200]
    print("PG-32 50MB HTTP upload + timeout constants recv120/idle15/total150/proc10/send120: PASS")
    db.close()
    print("P0C2 PG SCENARIOS ALL PASS")

if __name__ == "__main__":
    main()
