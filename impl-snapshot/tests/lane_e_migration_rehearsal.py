"""Lane E isolated 005->008 migration + rollback rehearsal (ephemeral PG).

Usage: AMOS_PG_ADMIN_URL=postgresql+psycopg://postgres@/postgres?host=/tmp/...&port=54331 \
  python tests/lane_e_migration_rehearsal.py
Non-production only; creates/drops ephemeral DBs via pg_guard.
"""
import os, subprocess, sys, tempfile
sys.path.insert(0, "tests")
os.environ["AMOS_ALLOW_DESTRUCTIVE_TEST_DB"] = "1"
from pg_guard import create_ephemeral, drop_ephemeral, verify

ADMIN = os.environ["AMOS_PG_ADMIN_URL"]
url, name = create_ephemeral(ADMIN)
print("ephemeral:", name, verify(url, name))
env = {**os.environ, "DATABASE_URL": url,
       "AMOS_PEPPER_V1": "test-pepper-not-a-real-secret"}
def run(args, e=env):
    r = subprocess.run([sys.executable, *args], capture_output=True, text=True, env=e)
    print(args[-2:], r.returncode)
    assert r.returncode == 0, (r.stdout[-2000:], r.stderr[-2000:])
    return r
def sql(q):
    code = f"from sqlalchemy import text;from app.db import engine\nwith engine.connect() as c: print(c.execute(text({q!r})).scalar())"
    return run(["-c", code]).stdout.strip().splitlines()[-1]
try:
    run(["-m", "alembic", "upgrade", "005"])
    assert sql("SELECT version_num FROM alembic_version") == "005"
    # backup at 005 (rollback rehearsal source)
    dump = os.path.join(tempfile.mkdtemp(), "pre008.dump")
    # pg_dump via psycopg-free path: use SQLAlchemy copy? Use pg_dump binary if on PATH
    import shutil
    pg_dump = shutil.which("pg_dump") or "/tmp/lane-e-pginstall/bin/pg_dump"
    r = subprocess.run([pg_dump, "-h", "/tmp/lane-e-pg", "-p", "54331", "-U", "postgres",
                        "-Fc", "-f", dump, name], capture_output=True, text=True,
                       env={**os.environ, "LD_LIBRARY_PATH": "/tmp/lane-e-pginstall/lib"})
    print("pg_dump", r.returncode, os.path.getsize(dump) if os.path.exists(dump) else 0)
    assert r.returncode == 0, r.stderr
    for rev in ("006", "007", "008"):
        run(["-m", "alembic", "upgrade", rev])
        assert sql("SELECT version_num FROM alembic_version") == rev
        print(f"upgrade {rev}: PASS")
    assert sql("SELECT count(*) FROM artifact_reclaim_ops") == "0"
    # downgrade rehearsal 008->007->008
    run(["-m", "alembic", "downgrade", "007"]); run(["-m", "alembic", "upgrade", "008"])
    print("downgrade 008->007->008: PASS")
    # restore rehearsal into second ephemeral DB
    url2, name2 = create_ephemeral(ADMIN)
    try:
        pg_restore = shutil.which("pg_restore") or "/tmp/lane-e-pginstall/bin/pg_restore"
        r = subprocess.run([pg_restore, "-h", "/tmp/lane-e-pg", "-p", "54331", "-U", "postgres",
                            "-d", name2, dump], capture_output=True, text=True,
                           env={**os.environ, "LD_LIBRARY_PATH": "/tmp/lane-e-pginstall/lib"})
        print("pg_restore", r.returncode, r.stderr[-500:])
        assert r.returncode == 0
        env2 = {**env, "DATABASE_URL": url2}
        out = run(["-c", "from sqlalchemy import text;from app.db import engine\n"
                         "with engine.connect() as c: print(c.execute(text("
                         "'SELECT version_num FROM alembic_version')).scalar())"], env2)
        assert out.stdout.strip().splitlines()[-1] == "005"
        print("restore-to-005 rehearsal: PASS")
    finally:
        drop_ephemeral(ADMIN, name2)
    print("LANE-E MIGRATION REHEARSAL: PASS")
finally:
    drop_ephemeral(ADMIN, name)
