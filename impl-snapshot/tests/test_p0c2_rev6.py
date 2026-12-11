"""P0-C2 Revision 6 tests: C2-I1-R5 reset-failure connection discard.

If both busy_timeout reset attempts fail, _reset_db_timeouts must not
swallow the failure and return a possibly poisoned connection to the
pool; it must invalidate/discard it so the next request gets a fresh
connection with busy_timeout=5000 and remains usable.

Fault injection: p0c_artifacts.text is monkeypatched to raise, so both
PRAGMA reset attempts fail (rollback runs between them). Uses a
file-backed SQLite engine of its own (discarding the shared in-memory
StaticPool connection would wipe the test DB, which is exactly the
discard semantics being proven). SQLite evidence only; PostgreSQL
remains PARTIAL (SET LOCAL expires with the transaction, unchanged).
"""
import os
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app import p0c_artifacts


def test_double_reset_failure_discards_connection(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/rev6.db",
                           connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    s = Session()
    s.execute(text("CREATE TABLE t (x INTEGER)"))
    s.execute(text("INSERT INTO t VALUES (1)"))
    s.commit()
    # request bound applied, as _bound_db_timeouts would leave it
    s.execute(text("PRAGMA busy_timeout = 1"))
    assert s.execute(text("PRAGMA busy_timeout")).scalar() == 1
    poisoned = s.connection().connection.dbapi_connection

    def boom(*a, **k):
        raise RuntimeError("injected reset failure")
    monkeypatch.setattr(p0c_artifacts, "text", boom)
    p0c_artifacts._reset_db_timeouts(s)  # both attempts fail
    monkeypatch.undo()
    s.close()

    # next request: fresh DBAPI connection, default timeout, usable
    s2 = Session()
    fresh = s2.connection().connection.dbapi_connection
    assert fresh is not poisoned, "poisoned connection returned to pool"
    assert s2.execute(text("PRAGMA busy_timeout")).scalar() == 5000
    assert s2.execute(text("SELECT COUNT(*) FROM t")).scalar() == 1
    s2.execute(text("INSERT INTO t VALUES (2)"))
    s2.commit()
    assert s2.execute(text("SELECT COUNT(*) FROM t")).scalar() == 2
    s2.close()
    engine.dispose()


def test_double_reset_failure_pending_rollback_discards(tmp_path, monkeypatch):
    """Same, but the session enters reset in pending-rollback state
    (real DB error first), the state the retry path exists for."""
    engine = create_engine(f"sqlite:///{tmp_path}/rev6b.db",
                           connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    s = Session()
    s.execute(text("CREATE TABLE t (x INTEGER)"))
    s.commit()
    s.execute(text("PRAGMA busy_timeout = 1"))
    poisoned = s.connection().connection.dbapi_connection
    try:
        s.execute(text("INSERT INTO nope VALUES (1)"))
    except Exception:
        pass  # pending-rollback

    def boom(*a, **k):
        raise RuntimeError("injected reset failure")
    monkeypatch.setattr(p0c_artifacts, "text", boom)
    p0c_artifacts._reset_db_timeouts(s)
    monkeypatch.undo()
    s.close()

    s2 = Session()
    fresh = s2.connection().connection.dbapi_connection
    assert fresh is not poisoned, "poisoned connection returned to pool"
    assert s2.execute(text("PRAGMA busy_timeout")).scalar() == 5000
    s2.execute(text("INSERT INTO t VALUES (1)"))
    s2.commit()
    s2.close()
    engine.dispose()
