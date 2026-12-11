"""Lane D Rev6 (D-R5-1): TRUE legacy-vs-CAS dual-process interleave.

Process A reads and holds an old ORM snapshot (unverified, verified=False),
pauses; process B commits a CAS transition to healthy/verified=True;
process A resumes through the legacy path with NO expected_revision.
Documented no-revision policy: serialize on fresh state via atomic claim,
so A's write succeeds on B's committed state (never stale-snapshot
overwrite), leaving healthy clears submit.verified in the same txn,
revision bumps exactly once per committed writer, audits exactly once each.
SQLite + PostgreSQL 16. Non-production, isolated DBs only.
The stale-expected_revision conflict case stays in
test_lane_d_rev5_registry_cas.py as a distinct test.
"""
import os, subprocess, sys, textwrap
import pytest

CHILD_LEGACY_NO_REVISION = textwrap.dedent("""
    import sys, time, os
    from app.db import SessionLocal
    from app import registry as reg
    from app.models import Agent
    db = SessionLocal()
    a = db.get(Agent, "cue")
    # Hold the old ORM snapshot open across B's commit.
    snap = (a.revision, a.status, [c.verified for c in a.capabilities])
    print("READY", *snap, flush=True)
    while not os.path.exists(sys.argv[1]):
        time.sleep(0.05)
    # Legacy call: NO expected_revision argument at all.
    out = reg.set_status(db, "cue", "degraded")
    print("WROTE", out.status, out.revision,
          [c.verified for c in out.capabilities])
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
    # Audit id is a random UUID; assert the exact action multiset.
    actions = sorted(r.action for r in db.query(AuditLog)
                     .filter_by(agent_id="cue").all())
    print(a.status, [c.verified for c in a.capabilities], a.revision,
          len(actions), ",".join(actions))
""")


def _run_true_legacy_interleave(env, tmp_path):
    root = os.path.join(os.path.dirname(__file__), "..")
    r = subprocess.run([sys.executable, "-c", SETUP], cwd=root, env=env,
                       capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr
    rev = int(r.stdout.strip().splitlines()[-1])
    signal = str(tmp_path / "go")
    legacy = subprocess.Popen(
        [sys.executable, "-c", CHILD_LEGACY_NO_REVISION, signal],
        cwd=root, env=env, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True)
    ready = legacy.stdout.readline()
    # A truly holds the pre-CAS snapshot: unverified / verified False.
    assert ready.startswith(f"READY {rev} unverified [False]"), ready
    r = subprocess.run([sys.executable, "-c", CAS, str(rev)], cwd=root,
                       env=env, capture_output=True, text=True, timeout=90)
    assert "CAS_OK" in r.stdout, (r.stdout, r.stderr)
    open(signal, "w").write("go")
    out, err = legacy.communicate(timeout=90)
    assert legacy.returncode == 0, (out, err)
    # No-revision legacy write serializes on fresh state and succeeds;
    # revision = rev + 2 (one bump for CAS, one for legacy), invariant kept.
    assert f"WROTE degraded {rev + 2} [False]" in out, (out, err)
    r = subprocess.run([sys.executable, "-c", CHECK], cwd=root, env=env,
                       capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr
    line = r.stdout.strip().splitlines()[-1]
    # Exact final state, exact revision, exact audit count + actions.
    assert line == (
        f"degraded [False] {rev + 2} 3 "
        "agent.register,agent.status.degraded,agent.transition"
    ), line


def test_true_legacy_no_revision_vs_cas_sqlite(tmp_path):
    env = dict(os.environ,
               DATABASE_URL="sqlite:///" + str(tmp_path / "rev6.db"),
               AMOS_PEPPER_V1="test-pepper-not-a-real-secret")
    _run_true_legacy_interleave(env, tmp_path)


@pytest.mark.skipif(not os.environ.get("AMOS_PG_ADMIN_URL"),
                    reason="PG16 evidence gated by AMOS_PG_ADMIN_URL")
def test_true_legacy_no_revision_vs_cas_pg16(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    from pg_guard import create_ephemeral, drop_ephemeral
    admin = os.environ["AMOS_PG_ADMIN_URL"]
    url, name = create_ephemeral(admin)
    try:
        env = dict(os.environ, DATABASE_URL=url,
                   AMOS_PEPPER_V1="test-pepper-not-a-real-secret")
        _run_true_legacy_interleave(env, tmp_path)
    finally:
        drop_ephemeral(admin, name)
