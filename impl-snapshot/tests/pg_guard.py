"""Fail-closed ephemeral PG test database guard (R4-1)."""
import os, re, secrets
from sqlalchemy import create_engine, text

def create_ephemeral(admin_url: str) -> tuple[str, str]:
    if os.environ.get("AMOS_ALLOW_DESTRUCTIVE_TEST_DB") != "1":
        raise RuntimeError("AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1 required")
    name = "amos_test_" + secrets.token_hex(6)
    assert re.fullmatch(r"amos_test_[0-9a-f]{12}", name)
    eng = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        ver = c.execute(text("SHOW server_version_num")).scalar()
        assert int(ver) // 10000 == 16, f"PG major must be 16, got {ver}"
        c.execute(text(f'CREATE DATABASE "{name}"'))
    from sqlalchemy.engine import make_url
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    verify(url, name)
    return url, name

def verify(url: str, expected_db: str):
    if os.environ.get("AMOS_ALLOW_DESTRUCTIVE_TEST_DB") != "1":
        raise RuntimeError("opt-in missing")
    if not re.fullmatch(r"amos_test_[0-9a-f]{12}", expected_db):
        raise RuntimeError("db not in ephemeral allowlist pattern")
    eng = create_engine(url)
    with eng.connect() as c:
        db, user = c.execute(text("SELECT current_database(), current_user")).one()
        ver = int(c.execute(text("SHOW server_version_num")).scalar()) // 10000
    if db != expected_db: raise RuntimeError(f"wrong database {db}")
    if ver != 16: raise RuntimeError(f"wrong PG major {ver}")
    return db, user, ver

def drop_ephemeral(admin_url: str, name: str):
    if not re.fullmatch(r"amos_test_[0-9a-f]{12}", name):
        raise RuntimeError("refuse drop non-ephemeral")
    eng = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
