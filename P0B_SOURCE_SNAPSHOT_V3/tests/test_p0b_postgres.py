import os, subprocess, sys, pytest
PG_URL = os.environ.get("AMOS_PG_TEST_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="AMOS_PG_TEST_URL not set: PostgreSQL BLOCKED (no SQLite fallback)")

def _env():
    return {**os.environ, "DATABASE_URL": PG_URL, "AMOS_PEPPER_V1": "test-pepper",
            "ADMIN_BOOTSTRAP_TOKEN": "test-bootstrap"}

def test_pg_migration_and_business_scenarios():
    assert "amos_test" in PG_URL or "test" in PG_URL, "refuse non-test database"
    from sqlalchemy import create_engine, text
    eng = create_engine(PG_URL)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE")); c.execute(text("CREATE SCHEMA public"))
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       capture_output=True, text=True, env=_env())
    print(r.stdout[-500:], r.stderr[-500:]); assert r.returncode == 0
    r = subprocess.run([sys.executable, "tests/pg_scenarios.py"],
                       capture_output=True, text=True, env=_env())
    print(r.stdout, r.stderr[-1000:]); assert r.returncode == 0 and "PG scenarios PASS" in r.stdout
    for target in ["005", "006"]:
        r = subprocess.run([sys.executable, "-m", "alembic", "downgrade" if target == "005" else "upgrade", target],
                           capture_output=True, text=True, env=_env())
        print(target, r.returncode, r.stderr[-300:]); assert r.returncode == 0
