"""Stage 2 — isolated PostgreSQL + multi-instance verification.

Two independent instances (separate engines/stores/processes, real TCP)
share one disposable PG backend. Covers the Stage 2 taskbook gaps not
already pinned by test_multi_replica.py / pg_*_scenarios.py:
concurrent session ownership, OAuth state races, lease expiry +
reclaim fencing, duplicate submission, process restart (SIGKILL)
survival, concurrent migration/startup, and disconnect recovery.

Requires AMOS_STAGE2_PG_DSN (postgresql://.../<db>_test) and
AMOS_STAGE2_PG_ADMIN_DSN for fresh-database tests; skipped otherwise.
Synthetic identities only; disposable database only.
"""
import os, signal, socket, subprocess, sys, threading, time, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
from datetime import datetime, timedelta, timezone
from pathlib import Path
import psycopg, pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

DSN = os.environ.get("AMOS_STAGE2_PG_DSN")
ADMIN = os.environ.get("AMOS_STAGE2_PG_ADMIN_DSN")
ROOT = Path(__file__).parent.parent
requires_pg = pytest.mark.skipif(
    not (DSN and DSN.rsplit("/", 1)[-1].endswith("_test")),
    reason="AMOS_STAGE2_PG_DSN disposable _test DB not set")
SA_URL = ("postgresql+psycopg://" + DSN.split("://", 1)[1]) if DSN else None


def uniq(p):
    return f"{p}-{uuid.uuid4().hex[:12]}"


@pytest.fixture(scope="module")
def hub():
    """Migrate the stage2 DB to head once; two independent engines."""
    env = {**os.environ, "DATABASE_URL": SA_URL}
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       cwd=ROOT, env=env, capture_output=True, text=True,
                       timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    engines = [create_engine(SA_URL, pool_pre_ping=True) for _ in range(2)]
    yield [sessionmaker(bind=e) for e in engines]
    for e in engines:
        e.dispose()


@pytest.fixture()
def backend():
    from app.gateway_shared import PgBackend
    return PgBackend(DSN)


class Ctx:
    def __init__(self, pid):
        self.principal_id = pid
        self.principal_type = "muse"
        self.correlation_id = uuid.uuid4().hex


def mk_principal(Session, typ="muse"):
    from app.models import Principal
    db = Session()
    p = Principal(type=typ)
    db.add(p); db.commit()
    pid = p.id; db.close()
    return pid


def mk_task(Session, owner, task_type):
    from app.models import Task
    db = Session()
    t = Task(objective="stage2 synthetic", status="queued",
             task_type=task_type, payload={"task_type": task_type},
             required_agents=[], owner_principal_id=owner)
    db.add(t); db.commit()
    tid = t.task_id; db.close()
    return tid


def race(fn_list):
    barrier = threading.Barrier(len(fn_list))
    out = [None] * len(fn_list)
    def run(i, fn):
        barrier.wait(timeout=30)
        try:
            out[i] = ("ok", fn())
        except Exception as e:  # noqa: BLE001 - asserted by caller
            out[i] = ("err", e)
    ts = [threading.Thread(target=run, args=(i, f))
          for i, f in enumerate(fn_list)]
    [t.start() for t in ts]; [t.join(timeout=60) for t in ts]
    return out


# ---------------------------------------------------------- sessions
@requires_pg
def test_concurrent_session_create_single_owner(backend):
    from app.gateway_shared import PgBackend
    stores = [PgBackend(DSN).sessions() for _ in range(2)]
    sid = uniq("sess")
    out = race([lambda: stores[0].create(sid, "principal-a", "2025-06-18"),
                lambda: stores[1].create(sid, "principal-b", "2025-06-18")])
    oks = [i for i, (s, _) in enumerate(out) if s == "ok"]
    errs = [v for s, v in out if s == "err"]
    assert len(oks) == 1 and len(errs) == 1, out
    assert isinstance(errs[0], psycopg.errors.UniqueViolation)
    winner = "principal-a" if oks[0] == 0 else "principal-b"
    assert stores[1 - oks[0]].get(sid)["principal"] == winner
    stores[0].delete(sid)


@requires_pg
def test_concurrent_emit_seq_unique_complete(backend):
    from app.gateway_shared import PgBackend
    stores = [PgBackend(DSN).sessions() for _ in range(2)]
    sid = uniq("sess")
    stores[0].create(sid, "principal-a", "2025-06-18")
    def emit_many(store, tag):
        return [store.emit(sid, {"tag": tag, "i": i}) for i in range(25)]
    out = race([lambda: emit_many(stores[0], "a"),
                lambda: emit_many(stores[1], "b")])
    seqs = sorted(out[0][1] + out[1][1])
    assert seqs == list(range(1, 51)), seqs
    events = stores[1].events_after(sid, 0)
    assert [s for s, _ in events] == list(range(1, 51))
    stores[0].delete(sid)


@requires_pg
def test_session_delete_vs_emit_never_resurrects(backend):
    from app.gateway_shared import PgBackend
    stores = [PgBackend(DSN).sessions() for _ in range(2)]
    for _ in range(20):
        sid = uniq("sess")
        stores[0].create(sid, "principal-a", "2025-06-18")
        out = race([lambda: stores[0].delete(sid),
                    lambda: stores[1].emit(sid, {"x": 1})])
        # emit either landed before delete or raised KeyError; in
        # both cases the session is gone everywhere afterwards.
        assert out[0][0] == "ok"
        assert out[1][0] == "ok" or isinstance(out[1][1], KeyError), out
        assert stores[0].get(sid) is None
        assert stores[1].events_after(sid, 0) is None


# ------------------------------------------------------------- OAuth
@requires_pg
def test_concurrent_oauth_code_pop_exactly_once(backend):
    from app.gateway_shared import PgBackend
    stores = [PgBackend(DSN).oauth_store() for _ in range(2)]
    code = uniq("code")
    stores[0].put_code(code, client_id="c1", redirect_uri="https://cb.invalid/x",
                       challenge="ch", resource="https://r.invalid/mcp",
                       subject="synthetic-subject", scope="",
                       exp=time.time() + 600)
    out = race([lambda: stores[i % 2].pop_code(code) for i in range(10)])
    got = [v for s, v in out if s == "ok" and v is not None]
    assert len(got) == 1 and got[0]["subject"] == "synthetic-subject", out


@requires_pg
def test_concurrent_refresh_exactly_one_winner(backend):
    from app.gateway_shared import PgBackend
    stores = [PgBackend(DSN).oauth_store() for _ in range(2)]
    fam, access, refresh = uniq("fam"), uniq("acc"), uniq("ref")
    stores[0].put_tokens(access, refresh, "synthetic-subject", "c1",
                         "https://r.invalid/mcp", "", fam,
                         time.time() + 600, time.time() + 3600)
    out = race([
        lambda: stores[0].refresh_atomic(refresh, "c1", uniq("a2"), uniq("r2"),
                                         time.time() + 600, time.time() + 3600)[0],
        lambda: stores[1].refresh_atomic(refresh, "c1", uniq("a3"), uniq("r3"),
                                         time.time() + 600, time.time() + 3600)[0],
    ])
    statuses = sorted(v for s, v in out)
    # One rotation wins; the concurrent duplicate is reuse and the
    # family is revoked everywhere (fail-closed, no split-brain).
    assert statuses == ["ok", "reuse"], out
    assert stores[0].get_access(access)["revoked"] == 1


# ------------------------------------------------------ hub claim/lease
@requires_pg
def test_concurrent_claim_single_owner(hub):
    from app.lease import do_claim
    from app.models import Task
    owner = mk_principal(hub[0], "chatgpt")
    claimants = [mk_principal(hub[0]) for _ in range(2)]
    tt = uniq("stage2type")
    tid = mk_task(hub[0], owner, tt)
    def claim(i):
        db = hub[i]()
        try:
            return do_claim(db, Ctx(claimants[i]), [tt], [], 1, uniq("req"))
        finally:
            db.close()
    out = race([lambda: claim(0), lambda: claim(1)])
    won = [v["tasks"] for s, v in out if s == "ok" and v["tasks"]]
    assert len(won) == 1 and won[0][0]["task_id"] == tid, out
    db = hub[0](); t = db.get(Task, tid)
    assert t.claim_count == 1 and t.lease_owner in claimants
    db.close()


@requires_pg
def test_duplicate_claim_submission_idempotent(hub):
    from app.lease import do_claim
    from app.models import Task
    owner = mk_principal(hub[0], "chatgpt")
    claimant = mk_principal(hub[0])
    tt = uniq("stage2type")
    tid = mk_task(hub[0], owner, tt)
    rid = uniq("req")
    def claim(i):
        db = hub[i]()
        try:
            return do_claim(db, Ctx(claimant), [tt], [], 1, rid)
        finally:
            db.close()
    out = race([lambda: claim(0), lambda: claim(1)])
    resps = [v for s, v in out if s == "ok"]
    assert len(resps) == 2 and resps[0] == resps[1], out
    assert [t["task_id"] for t in resps[0]["tasks"]] == [tid]
    db = hub[0](); assert db.get(Task, tid).claim_count == 1; db.close()


@requires_pg
def test_duplicate_task_submission_unique(hub):
    from app.models import Task
    owner = mk_principal(hub[0], "chatgpt")
    key = uniq("idem")
    def submit(i):
        db = hub[i]()
        try:
            t = Task(objective="dup", status="queued", task_type=uniq("t"),
                     payload={}, required_agents=[],
                     owner_principal_id=owner, idempotency_key=key)
            db.add(t); db.commit()
            return t.task_id
        finally:
            db.close()
    out = race([lambda: submit(0), lambda: submit(1)])
    oks = [v for s, v in out if s == "ok"]
    errs = [v for s, v in out if s == "err"]
    assert len(oks) == 1 and len(errs) == 1, out
    assert isinstance(errs[0], IntegrityError)
    db = hub[0]()
    n = db.query(Task).filter_by(owner_principal_id=owner,
                                 idempotency_key=key).count()
    assert n == 1; db.close()


@requires_pg
def test_lease_expiry_reclaim_fencing(hub):
    from fastapi import HTTPException
    from app.lease import adjudicate, do_claim, validate_lease
    from app.models import Task
    owner = mk_principal(hub[0], "chatgpt")
    first, second = mk_principal(hub[0]), mk_principal(hub[0])
    tt = uniq("stage2type")
    tid = mk_task(hub[0], owner, tt)
    db = hub[0]()
    r1 = do_claim(db, Ctx(first), [tt], [], 1, uniq("req"))["tasks"][0]
    db.close()
    # Force expiry, adjudicate from the other instance.
    db = hub[1](); t = db.get(Task, tid)
    t.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    assert adjudicate(db) == 1
    db.commit(); db.close()
    db = hub[1]()
    r2 = do_claim(db, Ctx(second), [tt], [], 1, uniq("req"))["tasks"][0]
    assert r2["task_id"] == tid and r2["lease_id"] != r1["lease_id"]
    assert r2["fencing_token"] > r1["fencing_token"]
    # Stale lease holder is fenced out; new holder validates.
    with pytest.raises(HTTPException) as ei:
        validate_lease(db, Ctx(first), tid, r1["lease_id"],
                       r1["fencing_token"], "task.renew")
    assert ei.value.status_code in (404, 409, 410)
    t = validate_lease(db, Ctx(second), tid, r2["lease_id"],
                       r2["fencing_token"], "task.renew")
    assert t.lease_owner == second
    db.rollback(); db.close()


# ------------------------------------------- concurrent startup/migrate
def fresh_db(name):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        c.execute(f'CREATE DATABASE "{name}"')
    return ADMIN.rsplit("/", 1)[0] + "/" + name


@requires_pg
@pytest.mark.skipif(not ADMIN, reason="AMOS_STAGE2_PG_ADMIN_DSN not set")
def test_concurrent_pgbackend_startup_fresh_db():
    from app.gateway_shared import PgBackend
    dsn = fresh_db("amos_stage2_startup_test")
    out = race([lambda: PgBackend(dsn) for _ in range(8)])
    assert all(s == "ok" for s, _ in out), out
    # And the shared tables are usable immediately.
    store = PgBackend(dsn).sessions()
    sid = uniq("sess"); store.create(sid, "p", "2025-06-18")
    assert store.get(sid)["principal"] == "p"


@requires_pg
@pytest.mark.skipif(not ADMIN, reason="AMOS_STAGE2_PG_ADMIN_DSN not set")
def test_concurrent_migration_fresh_db():
    dsn = fresh_db("amos_stage2_mig_test")
    sa = "postgresql+psycopg://" + dsn.split("://", 1)[1]
    env = {**os.environ, "DATABASE_URL": sa}
    procs = [subprocess.Popen(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True) for _ in range(3)]
    outs = [p.communicate(timeout=300) for p in procs]
    assert [p.returncode for p in procs] == [0, 0, 0], outs
    with psycopg.connect(dsn) as c:
        ver = c.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        tables = c.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname='public'"
        ).fetchone()[0]
    assert ver == "008" and tables >= 15, (ver, tables)
    # Rollback + re-upgrade on the same DB (migration reversibility).
    for args in (["downgrade", "base"], ["upgrade", "head"]):
        r = subprocess.run([sys.executable, "-m", "alembic", *args],
                           cwd=ROOT, env=env, capture_output=True,
                           text=True, timeout=300)
        assert r.returncode == 0, (args, r.stdout + r.stderr)


# ------------------------------------------------- restart + disconnect
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]; s.close(); return p


GATEWAY_CODE = """
import os, httpx, uvicorn
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
from app.gateway import Gateway
from app.gateway_shared import PgBackend
port = int(os.environ["STAGE2_GW_PORT"])
issuer = f"http://127.0.0.1:{port}"
gw = Gateway(hub_base="http://hub.invalid", resource=issuer + "/mcp",
             issuer=issuer,
             transport=httpx.MockTransport(
                 lambda r: httpx.Response(200, json={})),
             clients={"c1": {"redirect_uris": ["https://cb.invalid/x"],
                             "type": "public"}},
             subject_map={"chatgpt-1": {"hub_principal_id": "cg",
                                        "hub_token": "hub-tok"}},
             subject_provider=lambda req: "chatgpt-1",
             shared_backend=PgBackend(os.environ["AMOS_STAGE2_PG_DSN"]))
uvicorn.run(gw.app, host="127.0.0.1", port=port, log_level="warning")
"""


@requires_pg
def test_gateway_process_restart_session_survives(backend):
    import httpx
    port = free_port()
    env = {**os.environ, "STAGE2_GW_PORT": str(port)}
    # Seed token + session in shared backend (synthetic identity).
    oauth, sessions = backend.oauth_store(), backend.sessions()
    access, sid = uniq("acc"), uniq("sess")
    oauth.put_tokens(access, uniq("ref"), "chatgpt-1", "c1",
                     f"http://127.0.0.1:{port}/mcp", "", uniq("fam"),
                     time.time() + 600, time.time() + 3600)
    sessions.create(sid, "chatgpt-1", "2025-06-18")

    def tools_list():
        r = httpx.post(f"http://127.0.0.1:{port}/mcp", trust_env=False,
                       timeout=10,
                       headers={"Authorization": f"Bearer {access}",
                                "Accept": "application/json, text/event-stream",
                                "Mcp-Session-Id": sid,
                                "MCP-Protocol-Version": "2025-06-18"},
                       json={"jsonrpc": "2.0", "id": 1,
                             "method": "tools/list", "params": {}})
        return r

    def spawn():
        p = subprocess.Popen([sys.executable, "-c", GATEWAY_CODE], cwd=ROOT,
                             env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
        for _ in range(100):
            try:
                if tools_list().status_code == 200:
                    return p
            except Exception:
                pass
            time.sleep(0.1)
        p.kill(); raise RuntimeError("gateway did not start: "
                                     + p.communicate(timeout=10)[0][-500:])

    proc = spawn()
    try:
        assert len(tools_list().json()["result"]["tools"]) == 7
        proc.send_signal(signal.SIGKILL); proc.wait(timeout=10)
        proc = spawn()  # restart: same shared backend, no local state
        r = tools_list()
        assert r.status_code == 200, r.text
        assert len(r.json()["result"]["tools"]) == 7
    finally:
        proc.kill(); proc.wait(timeout=10)
    sessions.delete(sid)


@requires_pg
def test_disconnect_recovery_terminate_backends(hub, backend):
    # Kill every other backend connection to this DB (simulates
    # network drop / PG failover severing pooled connections), then
    # prove both gateway store and hub engine recover without
    # losing committed state.
    sessions = backend.sessions()
    sid = uniq("sess")
    sessions.create(sid, "principal-a", "2025-06-18")
    seq = sessions.emit(sid, {"before": "disconnect"})
    dbname = DSN.rsplit("/", 1)[-1]
    with psycopg.connect(ADMIN, autocommit=True) as c:
        killed = c.execute(
            "SELECT count(*) FROM (SELECT pg_terminate_backend(pid) "
            "FROM pg_stat_activity WHERE datname=%s AND pid<>pg_backend_pid()"
            ") s", (dbname,)).fetchone()[0]
    assert killed >= 1
    # Gateway store: fresh connection per op, state intact.
    assert sessions.get(sid)["seq"] == seq
    assert sessions.emit(sid, {"after": "reconnect"}) == seq + 1
    # Hub engine: pool_pre_ping discards severed connections.
    owner = mk_principal(hub[0], "chatgpt")
    tt = uniq("stage2type")
    tid = mk_task(hub[0], owner, tt)
    from app.lease import do_claim
    claimant = mk_principal(hub[1])
    db = hub[1]()
    r = do_claim(db, Ctx(claimant), [tt], [], 1, uniq("req"))
    db.close()
    assert [t["task_id"] for t in r["tasks"]] == [tid]
    sessions.delete(sid)
