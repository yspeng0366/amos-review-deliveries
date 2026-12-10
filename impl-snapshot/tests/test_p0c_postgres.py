import os, subprocess, sys, pytest
ADMIN_URL = os.environ.get("AMOS_PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="AMOS_PG_ADMIN_URL not set: PostgreSQL BLOCKED")

def test_pg_p0c_migration_and_scenarios():
    os.environ["AMOS_ALLOW_DESTRUCTIVE_TEST_DB"] = "1"
    sys.path.insert(0, "tests")
    from pg_guard import create_ephemeral, drop_ephemeral, verify
    url, name = create_ephemeral(ADMIN_URL)
    print("ephemeral db:", name, verify(url, name))
    env = {**os.environ, "DATABASE_URL": url, "AMOS_PEPPER_V1": "test-pepper",
           "ADMIN_BOOTSTRAP_TOKEN": "test-bootstrap"}
    try:
        for args in [["-m", "alembic", "upgrade", "head"],
                     ["tests/pg_p0c_scenarios.py"],
                     ["-m", "alembic", "downgrade", "006"],
                     ["-m", "alembic", "upgrade", "head"]]:
            r = subprocess.run([sys.executable, *args], capture_output=True, text=True, env=env)
            print(args, r.returncode, r.stdout[-1500:], r.stderr[-500:])
            assert r.returncode == 0
    finally:
        drop_ephemeral(ADMIN_URL, name)
