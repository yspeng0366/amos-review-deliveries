"""P0-C2 Revision 5 tests: C2-I1-R4 pooled SQLite busy_timeout restore.

_bound_db_timeouts sets a per-connection PRAGMA busy_timeout from the
remaining processing budget; it must be restored to the 5000ms default
on EVERY request exit, or the pooled connection carries a near-deadline
timeout into unrelated later requests (premature SQLITE_BUSY).

In-process tests observe PRAGMA busy_timeout on the pooled connection
(StaticPool: single connection) before/after successful upload,
idempotent replay, successful download, and an exception during the
bounded download audit commit. A subprocess test then proves the
behavioral consequence on a file DB: after a short-budget upload, an
unrelated write under a competing lock held longer than the request
bound (but < 5000ms) still succeeds by waiting.
SQLite evidence only; PostgreSQL claim remains PARTIAL (SET LOCAL
expires with the transaction, unchanged).
"""
import os, threading, time, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"
import httpx
import pytest
from sqlalchemy import text
from app.db import engine
from app import p0c_artifacts
from test_p0c2_rev2 import Server, PNG, client, claimed, env, upload  # noqa: F401  (env fixture)
from test_p0c2_rev4 import WriteLock, _in_thread

def _busy_timeout():
    with engine.connect() as c:
        return c.execute(text("PRAGMA busy_timeout")).scalar()

def test_busy_timeout_restored_all_paths(env, monkeypatch):
    # short budget: bound applied in-request is ~<1000ms, far from 5000,
    # so a missing restore is unambiguously observable afterwards
    monkeypatch.setenv("ARTIFACT_PROCESS_BUDGET_S", "1")
    assert _busy_timeout() == 5000
    tid, c = claimed(env)
    assert _busy_timeout() == 5000

    idem = uuid.uuid4().hex
    r = upload(env, tid, c, idem=idem)
    assert r.status_code == 201, r.text
    aid = r.json()["artifact_id"]
    assert _busy_timeout() == 5000, "successful upload poisoned pooled connection"

    r = upload(env, tid, c, idem=idem)  # idempotent replay commit path
    assert r.status_code == 200 and r.json()["artifact_id"] == aid
    assert _busy_timeout() == 5000, "idempotent replay poisoned pooled connection"

    d = client.get(f"/chatgpt/v1/artifacts/{aid}/download",
                   headers=env["H"](env["cg"]))
    assert d.status_code == 200 and d.content == PNG
    assert _busy_timeout() == 5000, "successful download poisoned pooled connection"

    # exception during the bounded download audit commit
    orig_enqueue = p0c_artifacts.enqueue
    def boom(*a, **k):
        raise RuntimeError("injected audit failure")
    monkeypatch.setattr(p0c_artifacts, "enqueue", boom)
    d = client.get(f"/chatgpt/v1/artifacts/{aid}/download",
                   headers=env["H"](env["cg"]))
    assert d.status_code == 503, d.text
    assert d.json()["detail"]["code"] == "audit_unavailable"
    assert _busy_timeout() == 5000, "failed download audit poisoned pooled connection"
    monkeypatch.setattr(p0c_artifacts, "enqueue", orig_enqueue)
    spool = env["tmp"] / "spool"
    assert not spool.exists() or os.listdir(spool) == []

    # pool still fully usable afterwards
    d = client.get(f"/chatgpt/v1/artifacts/{aid}/download",
                   headers=env["H"](env["cg"]))
    assert d.status_code == 200 and d.content == PNG
    r = upload(env, tid, c)
    assert r.status_code == 201, r.text
    assert _busy_timeout() == 5000

@pytest.fixture()
def srv(tmp_path):
    s = Server(tmp_path, {"ARTIFACT_PROCESS_BUDGET_S": "1"})
    yield s
    s.stop()

def test_pooled_connection_waits_under_competing_lock_after_upload(srv):
    """Behavioral pool-reuse proof (file DB, real HTTP): a 1s-budget
    upload bounds its connection to <1000ms; if that bound survived
    pool return, the next unrelated write under a competing lock held
    1.5s would fail SQLITE_BUSY instead of waiting (5000ms default)."""
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    r = srv.upload(tid, c, m1)
    assert r.status_code == 201, r.text
    lock = WriteLock(srv.dbfile)
    try:
        th, box = _in_thread(lambda: httpx.post(
            f"{srv.base}/chatgpt/v1/tasks",
            json={"objective": "o2", "task_type": "t-" + uuid.uuid4().hex[:8]},
            headers={"Authorization": f"Bearer {cg['token']}"}, timeout=30))
        time.sleep(1.5)  # > poisoned bound (<1s), < restored 5000ms
        lock.release()
        th.join(timeout=20)
        assert not th.is_alive()
    finally:
        try: lock.release()
        except Exception: pass
    r = box["r"]
    assert r.status_code in (200, 201), r.text
    assert box["elapsed"] >= 1.4  # it waited for the lock, not failed fast
