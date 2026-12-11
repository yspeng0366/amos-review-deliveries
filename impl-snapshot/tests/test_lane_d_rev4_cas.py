"""Lane D Rev4: Hub atomic CAS registry transition (D-REV3-1).
Dual-process race + second-writer interleave + legacy-path invariant.
Non-production, isolated file DB."""
import json, os, subprocess, sys, textwrap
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

def test_cas_promotion_and_conflict(db):
    a = _mk(db); rev0 = a.revision
    out = reg.transition_agent(db, "cue", rev0, "unverified",
                               "healthy", CAPS(True))
    assert out.status == "healthy" and out.revision == rev0 + 1
    # stale expected revision -> conflict, no overwrite
    with pytest.raises(reg.RegistryConflict):
        reg.transition_agent(db, "cue", rev0, "unverified",
                             "unverified", CAPS(False))
    cur = db.get(Agent, "cue"); db.refresh(cur)
    assert cur.status == "healthy"
    assert [c.verified for c in cur.capabilities] == [True]

def test_second_writer_downgrade_between_read_and_cas(db):
    a = _mk(db)
    reg.transition_agent(db, "cue", a.revision, "unverified",
                         "healthy", CAPS(True))
    seen = db.get(Agent, "cue"); db.refresh(seen)
    rev, status = seen.revision, seen.status  # verifier's read
    # second writer downgrades via legacy path before verifier writes
    reg.set_status(db, "cue", "unverified")
    with pytest.raises(reg.RegistryConflict):
        reg.transition_agent(db, "cue", rev, status, "healthy", CAPS(True))
    cur = db.get(Agent, "cue"); db.refresh(cur)
    # invariant: never non-healthy + verified=true; downgrade not lost
    assert cur.status == "unverified"
    assert [c.verified for c in cur.capabilities] == [False]

def test_legacy_paths_keep_invariant(db):
    a = _mk(db)
    with pytest.raises(reg.RegistryError):
        reg.replace_capabilities(db, "cue", CAPS(True))  # unverified+true
    db.rollback()
    reg.transition_agent(db, "cue", a.revision, "unverified",
                         "healthy", CAPS(True))
    reg.set_status(db, "cue", "degraded")  # leaving healthy clears flag
    cur = db.get(Agent, "cue"); db.refresh(cur)
    assert cur.status == "degraded"
    assert [c.verified for c in cur.capabilities] == [False]

CHILD = textwrap.dedent("""
    import json, sys
    from app.db import SessionLocal
    from app import registry as reg
    rev, status, verified = int(sys.argv[1]), sys.argv[2], sys.argv[3] == "1"
    caps = [{"name": "submit", "direction": "agent_to_tool", "verified": verified,
             "evidence_url": "https://example.invalid/e" if verified else None,
             "supports_status": True, "supports_result": True,
             "supports_cancel": False, "supports_stream": False,
             "supports_webhook": False, "notes": ""}]
    db = SessionLocal()
    try:
        reg.transition_agent(db, "cue", rev, "unverified", status, caps)
        print("WIN")
    except reg.RegistryConflict:
        print("CONFLICT")
""")

def test_dual_process_race_exactly_one_winner(tmp_path):
    dbfile = tmp_path / "cas.db"
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{dbfile}",
               AMOS_PEPPER_V1="test-pepper-not-a-real-secret")
    setup = textwrap.dedent("""
        from app.db import init_db, SessionLocal
        from app import registry as reg
        init_db(); db = SessionLocal()
        a = reg.register_agent(db, {"agent_id": "cue", "display_name": "Cue",
            "provider": "manus", "adapter_type": "browser", "capabilities": [{
            "name": "submit", "direction": "agent_to_tool", "verified": False,
            "evidence_url": None, "supports_status": True,
            "supports_result": True, "supports_cancel": False,
            "supports_stream": False, "supports_webhook": False,
            "notes": ""}]})
        print(a.revision)
    """)
    root = os.path.join(os.path.dirname(__file__), "..")
    r = subprocess.run([sys.executable, "-c", setup], cwd=root, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    rev = r.stdout.strip().splitlines()[-1]
    procs = [subprocess.Popen([sys.executable, "-c", CHILD, rev, st, v],
                              cwd=root, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)
             for st, v in (("healthy", "1"), ("unverified", "0"))]
    outs = [p.communicate(timeout=60) for p in procs]
    results = sorted(o[0].strip() for o in outs)
    assert results == ["CONFLICT", "WIN"], outs
    check = textwrap.dedent("""
        from app.db import SessionLocal
        from app.models import Agent
        db = SessionLocal(); a = db.get(Agent, "cue")
        print(a.status, [c.verified for c in a.capabilities], a.revision)
    """)
    r = subprocess.run([sys.executable, "-c", check], cwd=root, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    line = r.stdout.strip().splitlines()[-1]
    assert "unverified [True]" not in line  # invariant
    assert line.rsplit(" ", 1)[-1] == str(int(rev) + 1)  # one bump only
