import os, sys
os.environ["DATABASE_URL"] = "postgresql+psycopg://postgres@127.0.0.1:54334/amos_integration_test"
os.environ["ADMIN_BOOTSTRAP_TOKEN"] = "test-admin-token-not-a-real-secret"
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
# GA-R2-1: explicit single-worker declaration + per-process singleton
# lock so parallel test processes do not collide (deployment uses the
# fixed default lock path via app.gateway_main).
os.environ.setdefault("AMOS_GATEWAY_WORKERS", "1")
os.environ.setdefault("AMOS_GATEWAY_LOCK_PATH",
                      f"/tmp/amos-gateway-test-{os.getpid()}.lock")
sys.path.insert(0, "/home/hatch/workspace/amos-fix-wt")
import pytest
print("integration dialect: postgresql (amos_integration_test)")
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
os.environ.setdefault("AMOS_GATEWAY_STARTUP_GRACE", "0")
