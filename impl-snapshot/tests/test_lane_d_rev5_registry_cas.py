"""Lane D Rev5: every registry write entry CAS/row-lock (D-REV4-1).
Legacy-vs-CAS stale-read dual-process interleave, SQLite + PG16.
Non-production, isolated DBs only."""
import os, subprocess, sys, textwrap
import pytest
from app import registry as reg
from app.models import Agent

CAPS = lambda verified: [{
    "name": "submit", "direction": "agent_to_tool", "verified": verified,
    "evidence_url": "https://example.invalid/evidence" if verified else None,
    "supports_status": True, "supports_result": True,
    "supports_cancel": False, "supports_stream": False,
    "supports_webhook": False, "notes": ""}]

def _mk(db):
    return reg.register_agent(db, {
        "agent_id": "cue", "display_name": "Cue", "provider": "manus",
        "adapter_type": "browser", "capabilities": CAPS(False)})

def test_legacy_writers_stale_revision_conflict(db):
    a = _mk(db); rev0 = a.revision
    reg.transition_agent(db, "cue", rev0, "unverified", "healthy", CAPS(True))
    for fn in (
        lambda: reg.set_status(db, "cue", "unverified", expected_revision=rev0),
        lambda: reg.replace_capabilities(db, "cue", CAPS(False), expected_revision=rev0),
        lambda: reg.update_agent(db, "cue", {"display_name": "Stale"}, expected_revision=rev0),
        lambda: reg.disable_agent(db, "cue", expected_revision=rev0),
        lambda: reg.revoke_agent(db, "cue", expected_revision=rev0),
    ):
        with pytest.raises(reg.RegistryConflict):
            fn()
        db.rollback()
    cur = db.get(Agent, "cue"); db.refresh(cur)
    assert cur.status == "healthy" and cur.revision == rev0 + 1
    assert [c.verified for c in cur.capabilities] == [True]

def test_legacy_without_revision_serializes_on_fresh_state(db):
    a = _mk(db)
    reg.transition_agent(db, "cue", a.revision, "unverified", "healthy", CAPS(True))
    out = reg.set_status(db, "cue", "degraded")  # no revision: lock+fresh
    assert out.status == "degraded"
    assert [c.verified for c in out.capabilities] == [False]  # invariant kept

CHILD_LEGACY = textwrap.dedent("""
    import sys, time, os
    from app.db import SessionLocal
    from app import registry as reg
    from app.models import Agent
    db = SessionLocal()
    a = db.get(Agent, "cue"); rev = a.revision  # stale read, held open
    print("READY", rev, flush=True)
    # wait for parent signal file (CAS committed meanwhile)
    while not os.path.exists(sys.argv[1]):
        time.sleep(0.05)
    try:
        reg.set_status(db, "cue", "unverified", expected_revision=rev)
        print("WROTE")
    except reg.RegistryConflict:
        print("CONFLICT")
""")

SETUP = textwrap.dedent("""
    from app.db import init_db, SessionLocal
    from app import registry as reg
    init_db(); db = SessionLocal()
    caps=[{"name":"submit","direction":"agent_to_tool","verified":False,
      "evidence_url":None,"supports_status":True,"supports_result":True,
      "supports_cancel":False,"supports_stream":False,
      "supports_webhook":False,"notes":""}]
    a = reg.register_agent(db, {"agent_id":"cue","display_name":"Cue",
        "provider":"manus","adapter_type":"browser","capabilities":caps})
    print(a.revision)
""")

CAS = textwrap.dedent("""
    import sys
    from app.db import SessionLocal
    from app import registry as reg
    caps=[{"name":"submit","direction":"agent_to_tool","verified":True,
      "evidence_url":"https://example.invalid/e","supports_status":True,
      "supports_result":True,"supports_cancel":False,"supports_stream":False,
      "supports_webhook":False,"notes":""}]
    db = SessionLocal()
    reg.transition_agent(db, "cue", int(sys.argv[1]), "unverified", "healthy", caps)
    print("CAS_OK")
""")

CHECK = textwrap.dedent("""
    from app.db import SessionLocal
    from app.models import Agent, AuditLog
    db = SessionLocal(); a = db.get(Agent, "cue")
    audits = db.query(AuditLog).filter_by(agent_id="cue").count()
    print(a.status, [c.verified for c in a.capabilities], a.revision, audits)
""")

def _run_interleave(env, tmp_path):
    root = os.path.join(os.path.dirname(__file__), "..")
    r = subprocess.run([sys.executable, "-c", SETUP], cwd=root, env=env,
                       capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr
    rev = r.stdout.strip().splitlines()[-1]
    signal = str(tmp_path / "go")
    legacy = subprocess.Popen([sys.executable, "-c", CHILD_LEGACY, signal],
                              cwd=root, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)
    ready = legacy.stdout.readline()
    assert ready.startswith("READY"), ready
    r = subprocess.run([sys.executable, "-c", CAS, rev], cwd=root, env=env,
                       capture_output=True, text=True, timeout=90)
    assert "CAS_OK" in r.stdout, (r.stdout, r.stderr)
    open(signal, "w").write("go")
    out, err = legacy.communicate(timeout=90)
    assert "CONFLICT" in out and "WROTE" not in out, (out, err)
    r = subprocess.run([sys.executable, "-c", CHECK], cwd=root, env=env,
                       capture_output=True, text=True, timeout=90)
    line = r.stdout.strip().splitlines()[-1]
    # CAS state intact, exactly one revision bump, audit rows consistent
    assert line.startswith("healthy [True]"), line
    assert line.split()[-2] == str(int(rev) + 1), line

def test_dual_process_legacy_stale_vs_cas_sqlite(tmp_path):
    env = dict(os.environ,
               DATABASE_URL="sqlite:///" + str(tmp_path / "rev5.db"),
               AMOS_PEPPER_V1="test-pepper-not-a-real-secret")
    _run_interleave(env, tmp_path)

@pytest.mark.skipif(not os.environ.get("AMOS_PG_ADMIN_URL"),
                    reason="PG16 evidence gated by AMOS_PG_ADMIN_URL")
def test_dual_process_legacy_stale_vs_cas_pg16(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    from pg_guard import create_ephemeral, drop_ephemeral
    admin = os.environ["AMOS_PG_ADMIN_URL"]
    url, name = create_ephemeral(admin)
    try:
        env = dict(os.environ, DATABASE_URL=url,
                   AMOS_PEPPER_V1="test-pepper-not-a-real-secret")
        _run_interleave(env, tmp_path)
    finally:
        drop_ephemeral(admin, name)
