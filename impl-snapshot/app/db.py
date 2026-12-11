import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import DATABASE_URL

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
_kwargs = {}
if DATABASE_URL in ("sqlite://", "sqlite:///:memory:"):
    from sqlalchemy.pool import StaticPool
    _kwargs = {"poolclass": StaticPool}
elif not DATABASE_URL.startswith("sqlite"):
    _kwargs = {"pool_size": int(os.environ.get("DB_POOL_SIZE", "20")),
               "max_overflow": int(os.environ.get("DB_MAX_OVERFLOW", "10")),
               "pool_pre_ping": True}
elif os.environ.get("DB_POOL_SIZE"):
    # file-backed SQLite (tests/dev server): allow pool sizing so the
    # startup pool-budget gate (pool >= 7) can be satisfied explicitly
    _kwargs = {"pool_size": int(os.environ["DB_POOL_SIZE"]),
               "max_overflow": int(os.environ.get("DB_MAX_OVERFLOW", "10"))}
engine = create_engine(DATABASE_URL, connect_args=connect_args, **_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

class Base(DeclarativeBase):
    pass

def init_db():
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
