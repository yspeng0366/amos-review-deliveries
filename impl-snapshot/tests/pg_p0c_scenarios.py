"""P0-C1 PG scenarios PG-19..: run against ephemeral PG16 after alembic upgrade head."""
import os, subprocess, sys, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
from datetime import datetime, timedelta, timezone
from app.db import SessionLocal, engine
from app.models import Task, Principal, LongPollSlot, LongPollConfig
from app.principal_auth import issue_credential
from app.lease import do_claim
from app.rate_limit import acquire_slots, release_slots, ensure_config, change_g, check_claim_rate
from fastapi import HTTPException

class Ctx:
    def __init__(self, pid): self.principal_id = pid; self.principal_type = "muse"; self.correlation_id = uuid.uuid4().hex

def mk_principal(db, typ="muse"):
    p = Principal(type=typ); db.add(p); db.flush(); return p

def mk_task(db, owner, tt="t", required=None):
    t = Task(objective="o", status="queued", task_type=tt, payload={"task_type": tt},
             required_agents=required or [], owner_principal_id=owner)
    db.add(t); db.flush(); return t

def child_claim(pid, rid, max_tasks=1):
    code = f"""
import os, json
os.environ.setdefault("AMOS_PEPPER_V1","test-pepper-not-a-real-secret")
from app.db import SessionLocal
from app.lease import do_claim
class C: principal_id="{pid}"; principal_type="muse"; correlation_id="x"
db=SessionLocal()
try:
    r=do_claim(db,C(),["t"],[],{max_tasks},"{rid}")
    print(json.dumps([t["task_id"] for t in r["tasks"]]))
except Exception as e:
    print(json.dumps({{"error":getattr(e,"status_code",str(e))}}))
"""
    return subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=os.environ)

def main():
    assert engine.dialect.name == "postgresql"
    db = SessionLocal()
    cg = mk_principal(db, "chatgpt"); muses = [mk_principal(db) for _ in range(8)]
    db.commit()
    # PG-19 concurrent claim no double-claim (4 processes, 4 tasks)
    tids = [mk_task(db, cg.id).task_id for _ in range(4)]; db.commit()
    procs = [child_claim(m.id, uuid.uuid4().hex) for m in muses[:4]]
    got = []
    for p in procs:
        out, _ = p.communicate(timeout=60); got += eval(out.strip())
    assert sorted(got) == sorted(tids), got
    print("PG-19 concurrent claim no double-claim: PASS")
    # PG-20 idempotent dual-process same request id
    tid = mk_task(db, cg.id).task_id; db.commit()
    rid = uuid.uuid4().hex
    procs = [child_claim(muses[0].id, rid) for _ in range(2)]
    outs = [eval(p.communicate(timeout=60)[0].strip()) for p in procs]
    assert outs[0] == outs[1] == [tid], outs
    db.expire_all(); assert db.get(Task, tid).claim_count == 1
    print("PG-20 claim idempotency dual-process: PASS")
    # PG-21 REAL dual-process rate limit: 2 procs x3, limit 3 => 3x200+3x429 total
    import json as _json, time as _time, signal
    def spawn(code, env_extra=None):
        env={**os.environ, **(env_extra or {})}
        return subprocess.Popen([sys.executable,"-c",code],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
    go=f"/tmp/pgc_go_{uuid.uuid4().hex}"
    rate_code=f"""
import os,time
os.environ.setdefault("AMOS_PEPPER_V1","test-pepper-not-a-real-secret")
while not os.path.exists("{go}"): time.sleep(0.02)
from app.db import SessionLocal
from app.rate_limit import check_claim_rate
from fastapi import HTTPException
db=SessionLocal(); codes=[]
for _ in range(3):
    try: check_claim_rate(db,"{muses[1].id}"); codes.append(200)
    except HTTPException as e: codes.append(e.status_code)
print(codes)
"""
    procs=[spawn(rate_code,{"CLAIM_RATE_LIMIT_PER_MIN":"3"}) for _ in range(2)]
    _time.sleep(1); open(go,"w").write("go")
    allcodes=[]
    for p in procs:
        out,err=p.communicate(timeout=60); assert p.returncode==0,err; allcodes+=eval(out.strip())
    assert sorted(allcodes)==[200,200,200,429,429,429], allcodes
    print("PG-21 dual-process rate limit total not doubled: PASS",allcodes)
    # PG-22 REAL concurrent slot competition: 8 procs, G=4
    os.environ["LONG_POLL_GLOBAL_MAX"]="4"; ensure_config(db)
    go2=f"/tmp/pgc_go_{uuid.uuid4().hex}"; rel=f"/tmp/pgc_rel_{uuid.uuid4().hex}"
    slot_code=lambda pid: f"""
import os,time
os.environ.setdefault("AMOS_PEPPER_V1","test-pepper-not-a-real-secret")
from app.db import SessionLocal
from app.rate_limit import acquire_slots, release_slots
from fastapi import HTTPException
db=SessionLocal()
open("{go2}.ready."+"{pid}","w").write("r")
while not os.path.exists("{go2}"): time.sleep(0.02)
try:
    h=acquire_slots(db,"{pid}",5); print("OK",flush=True)
    while not os.path.exists("{rel}"): time.sleep(0.05)
    release_slots(db,h); print("RELEASED")
except HTTPException as e: print(e.status_code)
"""
    procs=[spawn(slot_code(m.id),{"LONG_POLL_GLOBAL_MAX":"4"}) for m in muses]
    import glob as _glob
    for _ in range(60):
        if len(_glob.glob(go2+".ready.*"))>=8: break
        _time.sleep(0.5)
    open(go2,"w").write("go")
    n=0
    for _ in range(40):
        _time.sleep(0.5); db.expire_all()
        n=db.query(LongPollSlot).filter_by(scope="global").count(); db.rollback()
        if n==4: break
    assert n==4, n
    open(rel,"w").write("rel")
    outs=[p.communicate(timeout=60)[0] for p in procs]
    assert sum("OK" in o for o in outs)==4 and sum("429" in o for o in outs)==4, outs
    db.expire_all(); assert db.query(LongPollSlot).filter_by(scope="global").count()==0; db.rollback()
    print("PG-22 8-process slot competition G=4 (4 OK/4x429, release frees): PASS")
    # PG-22b HTTP long-poll wait + slot release (real uvicorn)
    _,tok=issue_credential(db,muses[0]); db.commit()
    srv=spawn("import uvicorn; uvicorn.run('app.api:app',host='127.0.0.1',port=18741)",{"LONG_POLL_GLOBAL_MAX":"4"})
    try:
        import urllib.request
        for _ in range(50):
            try:
                urllib.request.urlopen("http://127.0.0.1:18741/health",timeout=2); break
            except Exception: _time.sleep(0.3)
        req=urllib.request.Request("http://127.0.0.1:18741/muse/v1/tasks/claim",
            data=_json.dumps({"supported_task_types":["nope"],"claim_request_id":uuid.uuid4().hex,"wait_seconds":3}).encode(),
            headers={"Content-Type":"application/json","Authorization":f"Bearer {tok}"})
        t0=_time.time(); resp=_json.loads(urllib.request.urlopen(req,timeout=15).read()); dt=_time.time()-t0
        assert resp=={"tasks":[]} and dt>=2.5, (resp,dt)
        db.expire_all(); assert db.query(LongPollSlot).filter_by(scope="global").count()==0; db.rollback()
        print(f"PG-22b HTTP long-poll waited {dt:.1f}s empty, slots released: PASS")
    finally:
        srv.terminate(); srv.wait(timeout=10)
    # PG-22c HTTP overload 429 + client disconnect prompt slot release (real uvicorn)
    srv=spawn("import uvicorn; uvicorn.run('app.api:app',host='127.0.0.1',port=18742)",{"LONG_POLL_GLOBAL_MAX":"4"})
    try:
        import urllib.request, urllib.error, socket as _sock
        for _ in range(50):
            try: urllib.request.urlopen("http://127.0.0.1:18742/health",timeout=2); break
            except Exception: _time.sleep(0.3)
        holders=[acquire_slots(db,m.id,25) for m in muses[:4]]
        req=urllib.request.Request("http://127.0.0.1:18742/muse/v1/tasks/claim",
            data=_json.dumps({"supported_task_types":["nope"],"claim_request_id":uuid.uuid4().hex,"wait_seconds":3}).encode(),
            headers={"Content-Type":"application/json","Authorization":f"Bearer {tok}"})
        try:
            urllib.request.urlopen(req,timeout=15); assert False, "expected 429"
        except urllib.error.HTTPError as e: assert e.code==429, e.code
        for h in holders: release_slots(db,h)
        db.expire_all(); assert db.query(LongPollSlot).filter_by(scope="global").count()==0; db.rollback()
        # disconnect while waiting: raw socket, close after slots held
        body=_json.dumps({"supported_task_types":["nope"],"claim_request_id":uuid.uuid4().hex,"wait_seconds":25}).encode()
        sk=_sock.create_connection(("127.0.0.1",18742),timeout=5)
        sk.sendall(b"POST /muse/v1/tasks/claim HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nAuthorization: Bearer "+tok.encode()+b"\r\nContent-Length: "+str(len(body)).encode()+b"\r\nConnection: close\r\n\r\n"+body)
        held=0
        for _ in range(20):
            _time.sleep(0.3); db.expire_all(); held=db.query(LongPollSlot).filter_by(scope="global").count(); db.rollback()
            if held==1: break
        assert held==1, held
        t_disc=_time.time(); sk.close()
        freed=None
        for _ in range(20):
            _time.sleep(0.3); db.expire_all(); n=db.query(LongPollSlot).filter_by(scope="global").count(); db.rollback()
            if n==0: freed=_time.time()-t_disc; break
        assert freed is not None and freed<5, freed
        print(f"PG-22c HTTP overload 429 no leak + disconnect slot freed in {freed:.1f}s: PASS")
    finally:
        srv.terminate(); srv.wait(timeout=10)
    # PG-23 mixed-G startup rejection (real subprocess startup gate, both directions after switch)
    def startup(g,pool="20",overflow="10"):
        code="from app.api import _startup; _startup(); print('STARTED')"
        p=spawn(code,{"LONG_POLL_GLOBAL_MAX":str(g),"DB_POOL_SIZE":pool,"DB_MAX_OVERFLOW":overflow})
        out,err=p.communicate(timeout=60); return p.returncode,out+err
    rc,out=startup(2); assert rc!=0 and "mismatch" in out, out[-500:]
    rc,out=startup(4); assert rc==0 and "STARTED" in out, out[-500:]
    rc,out=startup(4,pool="5"); assert rc!=0 and "pool budget" in out, out[-500:]
    rc,out=startup(4,pool="7",overflow="0"); assert rc!=0 and "pool budget" in out, out[-500:]
    db.expire_all(); cfg=db.get(LongPollConfig,1); cfg.state="draining"; cfg.pending_g=2; db.commit()
    rc,out=startup(4); assert rc!=0 and "draining" in out, out[-500:]
    db.expire_all(); cfg=db.get(LongPollConfig,1); cfg.state="active"; cfg.pending_g=None; db.commit()
    rc,out=startup(4); assert rc==0, out[-500:]
    print("PG-23a startup gate: mixed-G/draining/pool fail-fast, legal starts: PASS")
    # PG-23b drain switch while slots held + sampling + kill-mid-drain + timeout abort
    holders=[acquire_slots(db,m.id,10) for m in muses[:4]]
    chg=spawn("import os;os.environ.setdefault('AMOS_PEPPER_V1','test-pepper-not-a-real-secret');from app.db import SessionLocal;from app.rate_limit import change_g;print(change_g(SessionLocal(),2,drain_timeout=30))",{"LONG_POLL_GLOBAL_MAX":"4"})
    samples=[]
    for _ in range(10):
        _time.sleep(0.3); db.expire_all()
        samples.append(db.query(LongPollSlot).filter_by(scope="global").count()); db.rollback()
    assert max(samples)<=4 and chg.poll() is None, (samples,chg.poll())
    for h in holders: release_slots(db,h)
    out,err=chg.communicate(timeout=60); assert chg.returncode==0,err
    db.expire_all(); cfg=db.get(LongPollConfig,1)
    assert cfg.active_g==2 and cfg.state=="active"; epoch=cfg.config_epoch; db.rollback()
    rc,out=startup(4); assert rc!=0
    rc,out=startup(2); assert rc==0
    print("PG-23b drain-while-held switch 4->2 sampled<=G, reverse mixed-G rejected: PASS",samples)
    os.environ["LONG_POLL_GLOBAL_MAX"]="2"
    h1=acquire_slots(db,muses[0].id,10)
    try:
        change_g(db,4,drain_timeout=2); assert False
    except RuntimeError as e: assert "drain timeout" in str(e)
    db.expire_all(); cfg=db.get(LongPollConfig,1); assert cfg.state=="active" and cfg.active_g==2; db.rollback()
    chg=spawn("import os;os.environ.setdefault('AMOS_PEPPER_V1','test-pepper-not-a-real-secret');from app.db import SessionLocal;from app.rate_limit import change_g;print(change_g(SessionLocal(),4,drain_timeout=30))",{"LONG_POLL_GLOBAL_MAX":"2"})
    for _ in range(40):
        _time.sleep(0.5); db.expire_all(); _st=db.get(LongPollConfig,1).state; db.rollback()
        if _st=="draining": break
    chg.kill(); chg.wait()
    db.expire_all(); cfg=db.get(LongPollConfig,1); assert cfg.state=="draining", cfg.state; db.rollback()
    release_slots(db,h1)
    epoch=change_g(db,4,drain_timeout=10)  # idempotent resume after kill
    db.expire_all(); cfg=db.get(LongPollConfig,1); assert cfg.active_g==4 and cfg.state=="active"; db.rollback()
    os.environ["LONG_POLL_GLOBAL_MAX"]="4"
    print("PG-23c drain timeout abort + kill-mid-drain resume: PASS")
    # PG-24 REAL scanner process: SLA, singleton, kill/restart no duplicate
    from app.models import TaskEvent
    def mk_expired():
        tid=mk_task(db,cg.id).task_id; t=db.get(Task,tid)
        t.deadline_at=datetime.now(timezone.utc)-timedelta(seconds=1); db.commit(); return tid
    scan_env={"SCANNER_INTERVAL_SECONDS":"1","LONG_POLL_GLOBAL_MAX":"4"}
    tid2=mk_expired(); t0=_time.time()
    sc=spawn("from app.scanner import main; main()",scan_env)
    try:
        _time.sleep(4)  # several scanner transactions on dedicated lock conn
        sc2=spawn("from app.scanner import main; main()",scan_env)
        out2,err2=sc2.communicate(timeout=30)
        assert "another instance" in out2, out2+err2
        while _time.time()-t0<30:
            db.expire_all(); st=db.get(Task,tid2).status; db.rollback()
            if st=="timed_out": break
            _time.sleep(0.5)
        sla=_time.time()-t0; assert st=="timed_out" and sla<=30, (st,sla)
        print(f"PG-24a scanner process adjudicated in {sla:.1f}s (<=30 SLA), singleton lock: PASS")
    finally:
        sc.kill(); sc.wait()
    tid3=mk_expired()
    barrier=f"/tmp/pgc_scanner_barrier_{uuid.uuid4().hex}"
    sc=spawn("from app.scanner import main; main()",{**scan_env,"AMOS_TEST_SCANNER_BARRIER_FILE":barrier})
    for _ in range(60):
        if os.path.exists(barrier): break
        _time.sleep(0.5)
    assert os.path.exists(barrier), "scanner never reached pre-commit barrier"
    # Observable crash boundary: task row locked + transition flushed in the
    # scanner txn, not committed. Prove lock held: NOWAIT update must fail.
    from sqlalchemy import text as _text
    lock_held=False
    try:
        db.execute(_text("SELECT id FROM tasks WHERE id=:i FOR UPDATE NOWAIT"),{"i":tid3}); db.rollback()
    except Exception:
        lock_held=True; db.rollback()
    assert lock_held, "target row not locked at barrier"
    sc.kill(); sc.wait()  # SIGKILL in-flight, pre-commit
    assert sc.returncode==-9, sc.returncode
    from app.models import AuditOutbox, AuditLog
    def audit_counts():
        db.expire_all()
        ob=sum(1 for r in db.query(AuditOutbox).all()
               if r.payload.get("action")=="task.timed_out" and r.payload.get("resource_id")==tid3)
        lg=sum(1 for r in db.query(AuditLog).filter_by(action="task.timed_out").all() if (r.detail or {}).get("resource_id")==tid3)
        db.rollback(); return ob,lg
    db.expire_all(); st_at_kill=db.get(Task,tid3).status
    ev0=db.query(TaskEvent).filter_by(task_id=tid3,event_type="task.timed_out").count(); db.rollback()
    ob0,lg0=audit_counts()
    assert st_at_kill=="queued" and ev0==0 and ob0==0 and lg0==0, (st_at_kill,ev0,ob0,lg0)  # rolled back incl. audit outbox
    sc=spawn("from app.scanner import main; main()",scan_env)  # restart recovers
    try:
        for _ in range(40):
            _time.sleep(0.5); db.expire_all(); st=db.get(Task,tid3).status; db.rollback()
            if st=="timed_out": break
        assert st=="timed_out", (st_at_kill,st)
        ob1,lg1=audit_counts(); assert ob1==1, (ob1,lg1)  # exactly one audit-outbox row after recovery
        sc.kill(); sc.wait()  # kill again post-transition, restart once more
        sc=spawn("from app.scanner import main; main()",scan_env)
        _time.sleep(3)
        db.expire_all()
        ev=db.query(TaskEvent).filter_by(task_id=tid3,event_type="task.timed_out").count(); db.rollback()
        ob2,lg2=audit_counts()
        assert ev==1 and ob2==1, (ev,ob2,lg2)
        print(f"PG-24b scanner SIGKILL in-flight pre-commit (row locked, rc=-9, rollback state={st_at_kill} events=0 audit_outbox=0 audit_log=0) + restart audit_outbox=1 + restart again events=1 audit_outbox=1: PASS")
    finally:
        sc.kill(); sc.wait()
    # PG-25 lease races dual-process via real HTTP endpoints (TestClient per process)
    _,mtok=issue_credential(db,muses[0]); _,ctok=issue_credential(db,cg); db.commit()
    def mk_running(cancel=False):
        tid=mk_task(db,cg.id).task_id; t=db.get(Task,tid)
        t.status="running"; t.lease_owner=muses[0].id; t.lease_id=uuid.uuid4().hex
        t.execution_id=uuid.uuid4().hex; t.fencing_token=7; t.claim_count=1
        t.lease_expires_at=datetime.now(timezone.utc)+timedelta(seconds=120)
        t.cancel_requested=cancel; db.commit()
        return tid,t.lease_id,t.execution_id
    def race(calls):
        go3=f"/tmp/pgc_go_{uuid.uuid4().hex}"; procs=[]
        for method,path,body,token in calls:
            code=f"""
import os,time,json
os.environ.setdefault("AMOS_PEPPER_V1","test-pepper-not-a-real-secret")
os.environ["LONG_POLL_GLOBAL_MAX"]="4"
while not os.path.exists("{go3}"): time.sleep(0.02)
from fastapi.testclient import TestClient
from app.api import app
with TestClient(app, raise_server_exceptions=False) as c:
    r=c.request("{method}","{path}",json={body!r},headers=dict(Authorization="Bearer "+{token!r}))
    print(r.status_code)
"""
            procs.append(spawn(code,{"LONG_POLL_GLOBAL_MAX":"4"}))
        _time.sleep(2); open(go3,"w").write("go")
        codes=[int(p.communicate(timeout=90)[0].strip().splitlines()[-1]) for p in procs]
        return codes
    tid,lid,eid=mk_running(cancel=True)
    codes=race([("POST",f"/muse/v1/tasks/{tid}/cancel-ack",{"lease_id":lid,"fencing_token":7},mtok),
                ("POST",f"/muse/v1/tasks/{tid}/result",{"schema_version":"1.0","lease_id":lid,"fencing_token":7,"execution_id":eid,"status":"succeeded","summary":"x"},mtok)])
    db.expire_all(); st=db.get(Task,tid).status; db.rollback()
    assert sorted(codes)[0]==200 and sorted(codes)[1] in (404,409), codes
    assert st in ("cancelled","succeeded"), st
    print("PG-25a cancel-ack vs result race one winner:",codes,st,"PASS")
    tid,lid,eid=mk_running()
    codes=race([("POST",f"/chatgpt/v1/tasks/{tid}/cancel",None,ctok),
                ("POST",f"/muse/v1/tasks/{tid}/result",{"schema_version":"1.0","lease_id":lid,"fencing_token":7,"execution_id":eid,"status":"succeeded","summary":"x"},mtok)])
    db.expire_all(); t=db.get(Task,tid); st,cr=t.status,t.cancel_requested; db.rollback()
    assert sorted(codes) in ([200,409],[202,409]), codes  # exactly one winner
    if codes[0]==202: assert st=="running" and cr is True, (codes,st,cr)
    else: assert codes[1]==200 and st=="succeeded" and cr is False, (codes,st,cr)
    print("PG-25b cg-cancel vs result race first-committer-wins:",codes,st,"cancel_requested=",cr,"PASS")
    # both lock orders deterministically via TestClient
    from fastapi.testclient import TestClient
    from app.api import app as _app
    with TestClient(_app, raise_server_exceptions=False) as c:
        tid,lid,eid=mk_running()
        r1=c.post(f"/chatgpt/v1/tasks/{tid}/cancel",headers={"Authorization":f"Bearer {ctok}"})
        r2=c.post(f"/muse/v1/tasks/{tid}/result",json={"schema_version":"1.0","lease_id":lid,"fencing_token":7,"execution_id":eid,"status":"succeeded","summary":"x"},headers={"Authorization":f"Bearer {mtok}"})
        db.expire_all(); t=db.get(Task,tid); assert (r1.status_code,r2.status_code)==(202,409),(r1.status_code,r2.status_code)
        assert t.status=="running" and t.cancel_requested is True; db.rollback()
        tid,lid,eid=mk_running()
        r1=c.post(f"/muse/v1/tasks/{tid}/result",json={"schema_version":"1.0","lease_id":lid,"fencing_token":7,"execution_id":eid,"status":"succeeded","summary":"x"},headers={"Authorization":f"Bearer {mtok}"})
        r2=c.post(f"/chatgpt/v1/tasks/{tid}/cancel",headers={"Authorization":f"Bearer {ctok}"})
        db.expire_all(); t=db.get(Task,tid); assert (r1.status_code,r2.status_code)==(200,409),(r1.status_code,r2.status_code)
        assert t.status=="succeeded" and t.cancel_requested is False; db.rollback()
    print("PG-25b2 cancel/result both orders exact codes+state: PASS")
    tid,lid,eid=mk_running()
    codes=race([("POST",f"/muse/v1/tasks/{tid}/release",{"lease_id":lid,"fencing_token":7},mtok),
                ("POST",f"/muse/v1/tasks/{tid}/renew",{"lease_id":lid,"fencing_token":7},mtok)])
    db.expire_all(); st=db.get(Task,tid).status; db.rollback()
    assert 200 in codes and st in ("queued","running"), (codes,st)
    # serialized: renew-then-release = [200,200] queued; release-then-renew loser 404/409
    print("PG-25c release vs renew race:",codes,st,"PASS")
    # PG-25d/e release/renew vs reclaim (expired lease, independent processes)
    def reclaim_race(action):
        tid,lid,eid=mk_running()
        db.expire_all(); t=db.get(Task,tid)
        t.lease_expires_at=datetime.now(timezone.utc)-timedelta(seconds=1); db.commit()
        go4=f"/tmp/pgc_go_{uuid.uuid4().hex}"
        http_code=f"""
import os,time
os.environ.setdefault("AMOS_PEPPER_V1","test-pepper-not-a-real-secret"); os.environ["LONG_POLL_GLOBAL_MAX"]="4"
while not os.path.exists("{go4}"): time.sleep(0.02)
from fastapi.testclient import TestClient
from app.api import app
with TestClient(app, raise_server_exceptions=False) as c:
    r=c.post("/muse/v1/tasks/{tid}/{action}",json={{"lease_id":"{lid}","fencing_token":7}},headers={{"Authorization":"Bearer {mtok}"}})
    print(r.status_code)
"""
        rec_code=f"""
import os,time
os.environ.setdefault("AMOS_PEPPER_V1","test-pepper-not-a-real-secret")
while not os.path.exists("{go4}"): time.sleep(0.02)
from app.db import SessionLocal
from app.lease import adjudicate
db=SessionLocal(); n=adjudicate(db); db.commit(); print(n)
"""
        p1=spawn(http_code,{"LONG_POLL_GLOBAL_MAX":"4"}); p2=spawn(rec_code,{"LONG_POLL_GLOBAL_MAX":"4"})
        _time.sleep(2); open(go4,"w").write("go")
        code=int(p1.communicate(timeout=90)[0].strip().splitlines()[-1])
        changed=int(p2.communicate(timeout=90)[0].strip().splitlines()[-1])
        db.expire_all(); t=db.get(Task,tid)
        assert code in (404,410) and changed==1, (action,code,changed)  # reclaim sole winner
        assert t.status=="queued" and t.lease_id is None and t.fencing_token==8, (t.status,t.fencing_token)
        db.rollback()
        print(f"PG-25{'d' if action=='release' else 'e'} {action} vs reclaim: stale {code} vs adjudicate=1, queued fencing 7->8 PASS")
    reclaim_race("release"); reclaim_race("renew")
    db.close()
    print("P0C PG SCENARIOS ALL PASS")

if __name__ == "__main__":
    main()
