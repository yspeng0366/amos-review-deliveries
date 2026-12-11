"""P0-C2 PG fault injection: timeout-path failure audit bound on PostgreSQL.

PG counterpart of test_p0c2_rev4 (SQLite write lock). Same skeleton:
real-HTTP storage stall (Rev3 FaultS3) + a competing DB lock held across
the timeout handler; the failure-audit flush/commit must fail closed
within the processing budget (expired -> 1ms SET LOCAL lock_timeout,
no fresh allowance), report audit_written=false explicitly, and leave
no partial metadata/object/spool. Without the lock, the same timeout
path writes the failure audit exactly once (audit_written=true), and
the pool stays usable (SET LOCAL expires with the transaction).

Lock choice: the failure audit is a plain INSERT into audit_outbox
(random dedupe_key, no FK), so no pre-existing row lock can conflict
with it on PG -- row locks only block row updates/FOR UPDATE, not
inserts. The PG contention surface equivalent to SQLite's DB-wide
write lock for this INSERT is a table lock: LOCK TABLE audit_outbox
IN EXCLUSIVE MODE conflicts with the ROW EXCLUSIVE lock an INSERT
takes, so the audit flush waits on lock_timeout exactly as the
Rev4 busy_timeout path does. (The handler itself holds the task row
lock via validate_lease FOR UPDATE during the storage stall; that
does not block its own audit insert.)

Rev3 deadline semantics: budget 6s, storage stall 24s (>> budget).
Response must return well before stall natural end: assert elapsed <12s = stall/2
(budget 6 + put cleanup grace 0.5 + delete bound 0.5 + audit 1ms +
load tolerance 5). If handler waited for stall, elapsed >=24s. This
distinguishes deadline enforcement from stall-natural-end return.
Budget timer starts after multipart form receive (upload) / at
download handler entry, covers storage, audit flush+commit; cleanup
delete bounded 0.5s after expiry, audit no fresh allowance.

Gated by AMOS_PG_ADMIN_URL (admin URL of a PG16 server); ephemeral DB
via tests/pg_guard.py, dropped afterwards. No SQLite fallback.
"""
import os, sys, threading, time
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"
import httpx
import pytest
from sqlalchemy import create_engine, text
from test_p0c2_rev2 import Server, PNG, _wait_spool_empty
from test_p0c2_rev3 import FaultS3

ADMIN_URL = os.environ.get("AMOS_PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(
    not ADMIN_URL, reason="AMOS_PG_ADMIN_URL not set: PostgreSQL BLOCKED")


class PgServer(Server):
    """Rev2 real-HTTP Server pointed at the ephemeral PG database."""
    def __init__(self, tmp, pg_url, extra_env=None):
        self.pg_url = pg_url
        super().__init__(tmp, {"DATABASE_URL": pg_url, **(extra_env or {})})

    def _scalar(self, sql):
        eng = create_engine(self.pg_url)
        try:
            with eng.connect() as c:
                return c.execute(text(sql)).scalar()
        finally:
            eng.dispose()

    def artifact_rows(self):  # PG override of the sqlite3 helper
        return self._scalar("SELECT count(*) FROM artifacts")

    def audit_reasons(self):
        eng = create_engine(self.pg_url)
        try:
            with eng.connect() as c:
                rows = c.execute(text("SELECT payload FROM audit_outbox")).fetchall()
        finally:
            eng.dispose()
        return [(r[0] or {}).get("failure_reason") for r in rows]


class AuditTableLock:
    """Competing PG txn holding EXCLUSIVE on audit_outbox so the
    timeout handler's audit INSERT waits on its SET LOCAL
    lock_timeout. Released by rollback."""
    def __init__(self, pg_url):
        self.eng = create_engine(pg_url)
        self.con = self.eng.connect()
        self.txn = self.con.begin()
        # tolerate a short-lived outbox-deliverer txn holding ROW SHARE
        self.con.execute(text("SET LOCAL lock_timeout = '10s'"))
        self.con.execute(text("LOCK TABLE audit_outbox IN EXCLUSIVE MODE"))

    def release(self):
        try:
            self.txn.rollback()
        finally:
            self.con.close()
            self.eng.dispose()


@pytest.fixture()
def fault(tmp_path):
    os.environ["AMOS_ALLOW_DESTRUCTIVE_TEST_DB"] = "1"
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from pg_guard import create_ephemeral, drop_ephemeral
    url, name = create_ephemeral(ADMIN_URL)
    s3 = FaultS3(); s3.stall_seconds = 24.0
    srv = PgServer(tmp_path, url,
                   {**s3.env(), "ARTIFACT_PROCESS_BUDGET_S": "6"})
    yield s3, srv
    srv.stop(); s3.stop()
    drop_ephemeral(ADMIN_URL, name)


def _in_thread(fn):
    box = {}
    def run():
        t0 = time.monotonic()
        try: box["r"] = fn()
        except BaseException as e: box["exc"] = e
        box["elapsed"] = time.monotonic() - t0
    th = threading.Thread(target=run); th.start()
    return th, box


def test_pg_upload_timeout_audit_bounded_under_lock(fault):
    s3, srv = fault
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    base = srv.audit_reasons().count("process_budget_exceeded")
    s3.mode = "stall_part"
    th, box = _in_thread(lambda: srv.upload(tid, c, m1))
    # wait until multipart created (DB validate done, storage stalling),
    # then seize the audit lock before the 6s deadline expires
    deadline = time.monotonic() + 10
    while not s3.uploads and time.monotonic() < deadline:
        time.sleep(0.01)
    assert s3.uploads, "multipart never started"
    lock = AuditTableLock(srv.pg_url)
    try:
        th.join(timeout=30)
        assert not th.is_alive(), "upload hung past budget under PG lock"
    finally:
        lock.release()
    r, elapsed = box["r"], box["elapsed"]
    assert r.status_code == 503, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "process_budget_exceeded"
    assert detail["audit_written"] is False  # explicit audit failure
    assert elapsed < 12, f"deadline not enforced: {elapsed:.2f}s (budget 6s, stall 24s)"
    print(f"PG upload timeout under audit lock: elapsed={elapsed:.2f}s "
          f"audit_written=false")
    assert _wait_spool_empty(srv)
    assert srv.artifact_rows() == 0
    deadline = time.monotonic() + 15  # abort cleanup is async under load
    while time.monotonic() < deadline and not (
            s3.objects == {} and s3.uploads == {} and len(s3.aborted) == 1):
        time.sleep(0.05)
    assert s3.objects == {} and s3.uploads == {} and len(s3.aborted) == 1
    assert srv.audit_reasons().count("process_budget_exceeded") == base
    # same timeout without lock: audit commits exactly once
    th, box = _in_thread(lambda: srv.upload(tid, c, m1)); th.join(timeout=30)
    r = box["r"]
    assert r.status_code == 503 and r.json()["detail"]["audit_written"] is True
    assert box["elapsed"] < 12, f"no-lock deadline: {box['elapsed']:.2f}s"
    print(f"PG upload timeout no lock: elapsed={box['elapsed']:.2f}s audit_written=true")
    assert srv.audit_reasons().count("process_budget_exceeded") == base + 1
    assert _wait_spool_empty(srv) and srv.artifact_rows() == 0
    # lease/pool still usable afterwards (SET LOCAL did not poison pool)
    s3.mode = "normal"
    # 503 process_budget_exceeded is retryable by contract; under shared-CPU
    # load a healthy upload can exceed 4s. Same idem key, bounded retries.
    for _ in range(3):
        r = srv.upload(tid, c, m1, idem="lane-b-healthy-retry")
        if r.status_code in (200, 201): break
    assert r.status_code in (200, 201), r.text


def test_pg_download_timeout_audit_bounded_under_lock(fault):
    s3, srv = fault
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    for _ in range(3):  # retryable 503 under load, same idem key
        r = srv.upload(tid, c, m1, data=PNG + b"z" * 5000, idem="lane-b-dl-setup")
        if r.status_code in (200, 201): break
    assert r.status_code in (200, 201), r.text
    aid = r.json()["artifact_id"]
    def download():
        return httpx.get(f"{srv.base}/chatgpt/v1/artifacts/{aid}/download",
                         headers={"Authorization": f"Bearer {cg['token']}"},
                         timeout=30)
    base = srv.audit_reasons().count("process_budget_exceeded")
    s3.mode = "stall_get"; s3.get_started.clear()
    th, box = _in_thread(download)
    assert s3.get_started.wait(timeout=10), "storage GET never started"
    lock = AuditTableLock(srv.pg_url)
    try:
        th.join(timeout=30)
        assert not th.is_alive(), "download hung past budget under PG lock"
    finally:
        lock.release()
    d, elapsed = box["r"], box["elapsed"]
    assert d.status_code == 503, d.text
    detail = d.json()["detail"]
    assert detail["code"] == "process_budget_exceeded"
    assert detail["audit_written"] is False
    assert elapsed < 12, f"deadline not enforced: {elapsed:.2f}s (budget 6s, stall 24s)"
    print(f"PG download timeout under audit lock: elapsed={elapsed:.2f}s "
          f"audit_written=false")
    assert _wait_spool_empty(srv)
    assert srv.artifact_rows() == 1  # metadata untouched
    assert srv.audit_reasons().count("process_budget_exceeded") == base
    # same timeout without lock: audit commits exactly once
    th, box = _in_thread(download); th.join(timeout=30)
    d = box["r"]
    assert d.status_code == 503 and d.json()["detail"]["audit_written"] is True
    assert box["elapsed"] < 12, f"no-lock deadline: {box['elapsed']:.2f}s"
    print(f"PG download timeout no lock: elapsed={box['elapsed']:.2f}s audit_written=true")
    assert srv.audit_reasons().count("process_budget_exceeded") == base + 1
    assert _wait_spool_empty(srv) and srv.artifact_rows() == 1
    s3.mode = "normal"
    d = download()
    assert d.status_code == 200 and d.content == PNG + b"z" * 5000
    assert _wait_spool_empty(srv)
