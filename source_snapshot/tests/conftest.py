import os, sys
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["ADMIN_BOOTSTRAP_TOKEN"] = "test-admin-token-not-a-real-secret"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from app.db import Base, engine, SessionLocal, init_db

@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=engine)
    init_db()
    yield

@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.close()
