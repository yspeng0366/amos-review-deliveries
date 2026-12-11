"""FRR-R1-1: concurrent artifact upload must not bare-500 on DB lock
contention. Root cause was rollback-journal SQLite: one writer's
EXCLUSIVE commit locked out concurrent readers (auth/lease SELECTs),
and the upload held its read transaction across the storage write.
Fix: WAL for file SQLite, read txn released before the put, final
write transaction retried on lock errors within the process budget,
OperationalError mapped to retryable 503 at the API layer."""
import os, sqlite3, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"
from sqlalchemy.exc import OperationalError
from app import p0c_artifacts
from app.audit_outbox import AuditUnavailable
from test_p0c2_rev2 import client, claimed, env, upload  # noqa: F401  (env fixture)


def test_is_lock_error_chain():
    locked = OperationalError("SELECT", {}, sqlite3.OperationalError(
        "database is locked"))
    assert p0c_artifacts._is_lock_error(locked)
    wrapped = AuditUnavailable("audit_unavailable")
    wrapped.__cause__ = locked
    assert p0c_artifacts._is_lock_error(wrapped)
    assert not p0c_artifacts._is_lock_error(RuntimeError("boom"))


def test_upload_retries_final_phase_on_lock_error(env, monkeypatch):
    tid, c = claimed(env)
    orig_enqueue = p0c_artifacts.enqueue
    calls = {"n": 0}
    def flaky_enqueue(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise AuditUnavailable("audit_unavailable") from OperationalError(
                "INSERT", {}, sqlite3.OperationalError("database is locked"))
        return orig_enqueue(*a, **k)
    monkeypatch.setattr(p0c_artifacts, "enqueue", flaky_enqueue)
    r = upload(env, tid, c)
    assert r.status_code == 201, r.text
    assert calls["n"] == 2  # one lock failure, one successful retry


def test_upload_lock_error_past_budget_is_503_not_500(env, monkeypatch):
    tid, c = claimed(env)
    monkeypatch.setenv("ARTIFACT_PROCESS_BUDGET_S", "0.2")
    def always_locked(*a, **k):
        raise AuditUnavailable("audit_unavailable") from OperationalError(
            "INSERT", {}, sqlite3.OperationalError("database is locked"))
    monkeypatch.setattr(p0c_artifacts, "enqueue", always_locked)
    r = upload(env, tid, c)
    assert r.status_code == 503, r.text
    assert r.json()["detail"]["code"] in (
        "audit_unavailable", "process_budget_exceeded")


def test_file_sqlite_uses_wal(tmp_path):
    # The connect listener in app.db sets WAL on file-backed SQLite;
    # verify the pragma semantics the fix relies on: a reader is not
    # locked out while a writer holds an uncommitted transaction.
    dbfile = str(tmp_path / "wal.sqlite")
    w = sqlite3.connect(dbfile)
    assert w.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    w.execute("CREATE TABLE t (x)")
    w.commit()
    w.execute("BEGIN IMMEDIATE")
    w.execute("INSERT INTO t VALUES (1)")
    r = sqlite3.connect(dbfile, timeout=0.2)
    assert r.execute("SELECT count(*) FROM t").fetchone()[0] == 0
    r.close(); w.rollback(); w.close()


def test_middleware_auth_lock_error_is_503_not_500(env, monkeypatch):
    # Rev3: UploadAuthMiddleware is outer ASGI; FastAPI's
    # OperationalError handler cannot catch errors raised here.
    # authenticate() hitting "database is locked" must surface as
    # structured 503 through the real middleware stack.
    tid, c = claimed(env)
    def locked_auth(db, authorization):
        raise OperationalError("SELECT", {}, sqlite3.OperationalError(
            "database is locked"))
    monkeypatch.setattr(p0c_artifacts, "authenticate", locked_auth)
    r = upload(env, tid, c)
    assert r.status_code == 503, r.text
    assert r.json()["detail"]["code"] == "database_unavailable"


def test_app_engine_file_sqlite_wal_and_memory_untouched(tmp_path):
    # Rev3: verify app.db's connect listener on the real engine,
    # not manual PRAGMA. Subprocess so DATABASE_URL is read fresh.
    import subprocess, sys
    code = (
        "from app.db import engine\n"
        "with engine.connect() as c:\n"
        "    print(c.exec_driver_sql('PRAGMA journal_mode').scalar())\n")
    base_env = {**os.environ, "AMOS_PEPPER_V1": "test-pepper-not-a-real-secret"}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, env={**base_env, "DATABASE_URL":
                       f"sqlite:///{tmp_path}/app.sqlite"})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "wal", r.stdout
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, env={**base_env, "DATABASE_URL":
                       "sqlite:///:memory:"})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() != "wal", r.stdout
