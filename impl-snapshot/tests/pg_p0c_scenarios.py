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
    # PG-21 cross-process rate limit (small threshold)
    os.environ["CLAIM_RATE_LIMIT_PER_MIN"] = "3"
    codes = []
    for _ in range(5):
        try: check_claim_rate(db, muses[1].id); codes.append(200)
        except HTTPException as e: codes.append(e.status_code)
    assert codes.count(429) == 2, codes
    del os.environ["CLAIM_RATE_LIMIT_PER_MIN"]
    print("PG-21 cross-process rate limit bucket: PASS")
    # PG-22 slots: global G + principal 4, isolation, release
    os.environ["LONG_POLL_GLOBAL_MAX"] = "4"
    ensure_config(db)
    holders = []
    for m in muses[:4]:
        holders.append(acquire_slots(db, m.id, 5))
    try:
        acquire_slots(db, muses[4].id, 5); assert False, "global limit not enforced"
    except HTTPException as e: assert e.status_code == 429
    assert db.query(LongPollSlot).filter_by(scope="global").count() == 4
    assert db.query(LongPollSlot).filter_by(principal_id=muses[4].id).count() == 0  # no half-occupy
    release_slots(db, holders[0])
    h = acquire_slots(db, muses[4].id, 5); release_slots(db, h)
    for hd in holders[1:]: release_slots(db, hd)
    # principal limit 4
    hs = [acquire_slots(db, muses[0].id, 5) for _ in range(4)]
    try:
        acquire_slots(db, muses[0].id, 5); assert False
    except HTTPException as e: assert e.status_code == 429
    for hd in hs: release_slots(db, hd)
    print("PG-22 long-poll slots global/principal isolation: PASS")
    # PG-23 mixed G rejected + drain switch
    os.environ["LONG_POLL_GLOBAL_MAX"] = "2"
    try:
        ensure_config(db); assert False, "mixed G not rejected"
    except RuntimeError: pass
    epoch = change_g(db, 2, drain_timeout=5)
    cfg = db.get(LongPollConfig, 1); db.refresh(cfg)
    assert cfg.active_g == 2 and cfg.config_epoch == epoch and cfg.state == "active"
    ensure_config(db)  # local G=2 now matches
    h1 = acquire_slots(db, muses[0].id, 5); h2 = acquire_slots(db, muses[1].id, 5)
    try:
        acquire_slots(db, muses[2].id, 5); assert False
    except HTTPException as e: assert e.status_code == 429
    release_slots(db, h1); release_slots(db, h2)
    print("PG-23 mixed-G rejection + drain switch: PASS")
    # PG-24 scanner adjudication
    from app.scanner import run_once
    tid2 = mk_task(db, cg.id).task_id
    t = db.get(Task, tid2); t.deadline_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.commit()
    run_once(db); db.expire_all()
    assert db.get(Task, tid2).status == "timed_out"
    run_once(db); db.expire_all()
    assert db.get(Task, tid2).status == "timed_out"  # idempotent
    print("PG-24 scanner adjudication idempotent: PASS")
    db.close()
    print("P0C PG SCENARIOS ALL PASS")

if __name__ == "__main__":
    main()
