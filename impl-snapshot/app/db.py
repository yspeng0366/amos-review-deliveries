from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import DATABASE_URL

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
_kwargs = {}
if DATABASE_URL in ("sqlite:///:memory:", "sqlite://"):
    from sqlalchemy.pool import StaticPool
    _kwargs = {"poolclass": StaticPool}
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
