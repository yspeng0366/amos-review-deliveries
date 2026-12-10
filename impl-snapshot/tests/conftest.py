import os, sys
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["ADMIN_BOOTSTRAP_TOKEN"] = "test-admin-token-not-a-real-secret"
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
print("unit-test dialect: sqlite (PG tests gated by AMOS_PG_TEST_URL, no fallback)")
from app.db import Base, engine, SessionLocal, init_db

@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=engine)
    init_db()
    # seed formal ADMIN principal credential (old shared Bearer bypass closed)
    from app.models import Principal
    from app.principal_auth import hash_token, DEFAULT_SCOPES
    from app.models import Credential
    s = SessionLocal()
    admin = Principal(type="admin", display_name="test-admin"); s.add(admin); s.flush()
    s.add(Credential(principal_id=admin.id, token_hash=hash_token("test-admin-token-not-a-real-secret", 1),
                     scopes=DEFAULT_SCOPES["admin"]))
    s.commit(); s.close()
    yield

@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.close()
