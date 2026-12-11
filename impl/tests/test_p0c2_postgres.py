import os, subprocess, sys, tempfile, pytest
ADMIN_URL = os.environ.get("AMOS_PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="AMOS_PG_ADMIN_URL not set: PostgreSQL BLOCKED")

def test_pg_p0c2_migration_and_scenarios():
    os.environ["AMOS_ALLOW_DESTRUCTIVE_TEST_DB"] = "1"
    sys.path.insert(0, "tests")
    from pg_guard import create_ephemeral, drop_ephemeral, verify
    url, name = create_ephemeral(ADMIN_URL)
    print("ephemeral db:", name, verify(url, name))
    store = tempfile.mkdtemp(prefix="amos-pgc2-store-")
    env = {**os.environ, "DATABASE_URL": url, "ADMIN_BOOTSTRAP_TOKEN": "test-bootstrap",
           "AMOS_ARTIFACT_DIR": store, "LONG_POLL_GLOBAL_MAX": "4"}
    def run(args):
        r = subprocess.run([sys.executable, *args], capture_output=True, text=True, env=env)
        print(args, r.returncode, r.stdout[-2500:], r.stderr[-800:])
        assert r.returncode == 0, (args, r.stdout, r.stderr)
        return r
    try:
        run(["-m", "alembic", "upgrade", "007"])
        # legacy rows for 008 backfill: owned task artifact + ownerless artifact
        seed = """
import os
os.environ.setdefault("AMOS_PEPPER_V1","test-pepper-not-a-real-secret")
from sqlalchemy import text
from app.db import engine
with engine.begin() as c:
    c.execute(text("INSERT INTO principals (id,type,display_name,status) VALUES ('cg1','chatgpt','','active')"))
    c.execute(text("INSERT INTO tasks (task_id,objective,requester,status,owner_principal_id,required_agents,plan,payload,claim_count,cancel_requested,fencing_token) VALUES ('task1','o','u','queued','cg1','[]','{}','{}',0,false,0)"))
    c.execute(text("INSERT INTO tasks (task_id,objective,requester,status,required_agents,plan,payload,claim_count,cancel_requested,fencing_token) VALUES ('task2','o','u','queued','[]','{}','{}',0,false,0)"))
    c.execute(text("INSERT INTO artifacts (artifact_id,task_id,filename,verification_status,source) VALUES ('art1','task1','a.png','verified','upload')"))
    c.execute(text("INSERT INTO artifacts (artifact_id,task_id,filename,verification_status,source) VALUES ('art2','task2','b.png','verified','upload')"))
print("seeded legacy")
"""
        run(["-c", seed])
        run(["-m", "alembic", "upgrade", "head"])
        check = """
from sqlalchemy import text
from app.db import engine
with engine.connect() as c:
    rows = dict(c.execute(text("SELECT artifact_id, owner_principal_id FROM artifacts")).fetchall())
    assert rows == {"art1": "cg1", "art2": None}, rows
    assert c.execute(text("SELECT count(*) FROM artifact_reclaim_ops")).scalar() == 0
print("PG-33 migration 008 backfill owned=cg1 ownerless=NULL: PASS")
"""
        run(["-c", check])
        run(["tests/pg_p0c2_scenarios.py"])
        run(["-m", "alembic", "downgrade", "007"])
        run(["-m", "alembic", "upgrade", "head"])
        print("migration 008 up->down007->up: PASS")
    finally:
        drop_ephemeral(ADMIN_URL, name)
