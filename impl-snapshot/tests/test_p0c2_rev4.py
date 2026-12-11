"""P0-C2 Revision 4 tests: C2-I1-R3 timeout-path failure audit bound.

Real-HTTP storage stall (Rev3 FaultS3) + a competing SQLite write lock
held across the timeout handler: the failure-audit flush/commit must
fail closed within the processing budget (expired -> 1ms minimal wait,
no fresh allowance), report audit_written=false explicitly, and leave
no partial metadata/object/spool. Without the lock, the same timeout
path writes the failure audit exactly once (audit_written=true).
SQLite lock evidence only; PostgreSQL claim remains PARTIAL.
"""
import os, sqlite3, threading, time
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"
import httpx
import pytest
from test_p0c2_rev2 import Server, PNG, _wait_spool_empty
from test_p0c2_rev3 import FaultS3, _audit_reasons, _wait_aborted, _assert_server_budget

@pytest.fixture()
def fault(tmp_path):
    s3 = FaultS3()
    srv = Server(tmp_path, {**s3.env(), "ARTIFACT_PROCESS_BUDGET_S": "1"})
    yield s3, srv
    srv.stop(); s3.stop()

class WriteLock:
    """Competing DB writer: BEGIN IMMEDIATE holds RESERVED lock so any
    other connection's write flush/commit hits busy_timeout."""
    def __init__(self, dbfile):
        self.con = sqlite3.connect(dbfile, timeout=10)
        self.con.execute("BEGIN IMMEDIATE")
        self.con.execute("UPDATE tasks SET objective=objective")
    def release(self):
        try: self.con.execute("ROLLBACK")
        finally: self.con.close()

def _in_thread(fn):
    box = {}
    def run():
        t0 = time.monotonic()
        try: box["r"] = fn()
        except BaseException as e: box["exc"] = e
        box["elapsed"] = time.monotonic() - t0
    th = threading.Thread(target=run); th.start()
    return th, box

def test_upload_timeout_audit_bounded_under_db_lock(fault):
    s3, srv = fault
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    s3.mode = "stall_part"
    th, box = _in_thread(lambda: srv.upload(tid, c, m1))
    # wait until multipart created (DB validate done, storage stalling),
    # then seize the write lock before the 1s deadline expires
    for _ in range(100):
        if s3.uploads: break
        time.sleep(0.02)
    assert s3.uploads, "multipart never started"
    lock = WriteLock(srv.dbfile)
    try:
        th.join(timeout=20)
        assert not th.is_alive(), "upload hung past budget under DB lock"
    finally:
        lock.release()
    r, elapsed = box["r"], box["elapsed"]
    assert r.status_code == 503, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "process_budget_exceeded"
    assert detail["audit_written"] is False  # explicit audit failure
    _assert_server_budget(r, 1, "upload timeout under DB lock")
    assert elapsed < 4.5, f"timeout audit not bounded: {elapsed:.2f}s (budget 1s)"
    assert _wait_spool_empty(srv)
    assert srv.artifact_rows() == 0
    assert s3.objects == {} and _wait_aborted(s3)
    assert _audit_reasons(srv).count("process_budget_exceeded") == 0
    # same timeout without lock: audit commits exactly once
    th, box = _in_thread(lambda: srv.upload(tid, c, m1)); th.join(timeout=20)
    r = box["r"]
    assert r.status_code == 503 and r.json()["detail"]["audit_written"] is True
    _assert_server_budget(r, 1, "upload timeout no lock")
    assert _audit_reasons(srv).count("process_budget_exceeded") == 1
    assert _wait_spool_empty(srv) and srv.artifact_rows() == 0
    # lease/pool still usable afterwards (busy_timeout not poisoned)
    s3.mode = "normal"
    r = srv.upload(tid, c, m1)
    assert r.status_code == 201, r.text

def test_download_timeout_audit_bounded_under_db_lock(fault):
    s3, srv = fault
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    r = srv.upload(tid, c, m1, data=PNG + b"z" * 5000)
    assert r.status_code == 201, r.text
    aid = r.json()["artifact_id"]
    def download():
        return httpx.get(f"{srv.base}/chatgpt/v1/artifacts/{aid}/download",
                         headers={"Authorization": f"Bearer {cg['token']}"},
                         timeout=30)
    s3.mode = "stall_get"
    th, box = _in_thread(download)
    time.sleep(0.3)  # handler DB reads done, storage read stalling
    lock = WriteLock(srv.dbfile)
    try:
        th.join(timeout=20)
        assert not th.is_alive(), "download hung past budget under DB lock"
    finally:
        lock.release()
    d, elapsed = box["r"], box["elapsed"]
    assert d.status_code == 503, d.text
    detail = d.json()["detail"]
    assert detail["code"] == "process_budget_exceeded"
    assert detail["audit_written"] is False
    _assert_server_budget(d, 1, "download timeout under DB lock")
    assert elapsed < 4.5, f"timeout audit not bounded: {elapsed:.2f}s (budget 1s)"
    assert _wait_spool_empty(srv)
    assert srv.artifact_rows() == 1  # metadata untouched
    assert _audit_reasons(srv).count("process_budget_exceeded") == 0
    # same timeout without lock: audit commits exactly once
    th, box = _in_thread(download); th.join(timeout=20)
    d = box["r"]
    assert d.status_code == 503 and d.json()["detail"]["audit_written"] is True
    _assert_server_budget(d, 1, "download timeout no lock")
    assert _audit_reasons(srv).count("process_budget_exceeded") == 1
    assert _wait_spool_empty(srv) and srv.artifact_rows() == 1
    s3.mode = "normal"
    d = download()
    assert d.status_code == 200 and d.content == PNG + b"z" * 5000
    assert _wait_spool_empty(srv)
