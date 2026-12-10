import os, subprocess, sys, pytest
ADMIN_URL = os.environ.get("AMOS_PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="AMOS_PG_ADMIN_URL not set: PostgreSQL BLOCKED")

def test_pg_ephemeral_business_and_migration():
    os.environ["AMOS_ALLOW_DESTRUCTIVE_TEST_DB"] = "1"
    sys.path.insert(0, "tests")
    from pg_guard import create_ephemeral, drop_ephemeral, verify
    url, name = create_ephemeral(ADMIN_URL)
    print("ephemeral db:", name, verify(url, name))
    env = {**os.environ, "DATABASE_URL": url, "AMOS_PEPPER_V1": "test-pepper",
           "ADMIN_BOOTSTRAP_TOKEN": "test-bootstrap"}
    try:
        for args in [["-m", "alembic", "upgrade", "head"], ["tests/pg_scenarios.py"],
                     ["-m", "alembic", "downgrade", "005"], ["-m", "alembic", "upgrade", "006"]]:
            r = subprocess.run([sys.executable, *args], capture_output=True, text=True, env=env)
            print(args, r.returncode, r.stdout[-800:], r.stderr[-300:])
            assert r.returncode == 0
    finally:
        drop_ephemeral(ADMIN_URL, name)

def test_guard_rejects_misleading_name():
    sys.path.insert(0, "tests")
    from pg_guard import verify
    os.environ["AMOS_ALLOW_DESTRUCTIVE_TEST_DB"] = "1"
    with pytest.raises(RuntimeError):
        verify(ADMIN_URL, "production_test_db")
