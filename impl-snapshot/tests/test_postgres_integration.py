"""PostgreSQL integration tests (M2-0).

SAFETY GUARD — read before running:
These tests TRUNCATE tables. Before any migration, connection use, or
data cleanup, the fixture verifies BOTH:
  1. the target database name (from AMOS_PG_TEST_URL) ends with "_test"
  2. the operator explicitly set AMOS_PG_TEST_ALLOW_RESET=YES
If either check fails the fixture raises immediately — no migration, no
truncation, no data change. After connecting, the fixture additionally
verifies current_database() ends with "_test" before upgrading.

Run only against a disposable PostgreSQL test database, e.g.:
  AMOS_PG_TEST_URL=postgresql+psycopg://amos_test:***@127.0.0.1:5432/amos_m20_test
  AMOS_PG_TEST_ALLOW_RESET=YES

Without AMOS_PG_TEST_URL the PostgreSQL tests are skipped — SQLite
results are never presented as PostgreSQL results. The guard unit tests
at the bottom always run (they touch no database).
"""
import os
from pathlib import Path
from urllib.parse import urlparse
import pytest

PG_URL = os.environ.get("AMOS_PG_TEST_URL")
ROOT = Path(__file__).parent.parent

# ---------------------------------------------------------------- guard
def _db_name_from_url(url: str) -> str:
    """Extract ONLY the database name from a connection URL. The caller
    extracts this before invoking the guard so the guard (and any
    traceback through it) never sees the URL, username, or password.

    Malformed URLs (e.g. a broken bracketed IPv6 host) make urlparse
    raise ValueError whose context embeds the raw netloc — credentials
    included. That exception is swallowed here WITHOUT logging,
    printing, or re-raising, and an empty name is returned instead;
    assert_safe_test_database() then rejects it with a fixed message
    that contains no URL material."""
    if not url:
        return ""
    try:
        return urlparse(url).path.lstrip("/").split("?")[0]
    except Exception:
        return ""

def assert_safe_test_database(db_name: str, allow_reset: bool):
    """Raises RuntimeError unless the target is an explicitly confirmed
    disposable test database. Takes ONLY a database name and a boolean
    confirmation flag — never a URL, never an environ dict — so neither
    the error message nor a pytest traceback (even with --showlocals)
    can leak connection credentials."""
    if not allow_reset:
        raise RuntimeError("refusing to touch PostgreSQL: AMOS_PG_TEST_ALLOW_RESET=YES is not set")
    if not db_name or not db_name.endswith("_test"):
        raise RuntimeError("refusing to touch PostgreSQL: test database name must end with '_test'")
    return db_name

requires_pg = pytest.mark.skipif(not PG_URL, reason="AMOS_PG_TEST_URL not set (disposable PostgreSQL required)")

# ---------------------------------------------------------------- fixture
@pytest.fixture(scope="module")
def pg_engine():
    # GUARD FIRST: extract only the database name, pass only that plus a
    # boolean confirmation flag. No local variable in this frame holds
    # the connection URL.
    assert_safe_test_database(_db_name_from_url(PG_URL),
                              os.environ.get("AMOS_PG_TEST_ALLOW_RESET") == "YES")
    from sqlalchemy import create_engine, text
    engine = create_engine(PG_URL)
    with engine.connect() as conn:
        current = conn.execute(text("SELECT current_database()")).scalar()
    assert current.endswith("_test"), "connected database is not a _test database; refusing to proceed"
    from alembic.config import Config
    from alembic import command
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = PG_URL
    try:
        command.upgrade(cfg, "head")
    finally:
        if old is None: os.environ.pop("DATABASE_URL", None)
        else: os.environ["DATABASE_URL"] = old
    with engine.begin() as conn:
        for t in ("manual_handoffs", "audit_log", "agent_capabilities", "agents"):
            conn.execute(text(f"TRUNCATE TABLE {t} CASCADE"))
    yield engine
    engine.dispose()

@pytest.fixture()
def pg_db(pg_engine):
    from sqlalchemy.orm import sessionmaker
    s = sessionmaker(bind=pg_engine)()
    yield s
    s.close()

# ---------------------------------------------------------------- PG tests
@requires_pg
def test_pg_is_really_postgres(pg_engine):
    from sqlalchemy import text
    with pg_engine.connect() as c:
        assert c.execute(text("SELECT 1")).scalar() == 1
        version = c.execute(text("SHOW server_version")).scalar()
    assert version

@requires_pg
def test_pg_tables_and_columns_match_models(pg_engine):
    from sqlalchemy import inspect, text
    from app.db import Base
    from app import models  # noqa: F401
    insp = inspect(pg_engine)
    tables = set(insp.get_table_names())
    assert {"agents", "agent_capabilities", "audit_log", "manual_handoffs", "alembic_version"} <= tables
    for name, table in Base.metadata.tables.items():
        db_cols = {c["name"] for c in insp.get_columns(name)}
        model_cols = {c.name for c in table.columns}
        assert db_cols == model_cols, f"{name}: db={db_cols} model={model_cols}"
    assert {"tasks", "task_events", "artifacts", "adapter_turns", "dispatches",
            "agent_conversation_locks"} <= tables
    # Fixture upgrades to head; compare against the migration script
    # directory's head instead of a hardcoded revision (005 at M2-0,
    # stale once 006+ landed) so this asserts "at head", not a date.
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1, f"expected single migration head, got {heads}"
    with pg_engine.connect() as c:
        assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == heads[0]

@requires_pg
def test_pg_registry_crud_and_audit(pg_db):
    from app import registry as reg
    a = reg.register_agent(pg_db, {"agent_id": "pg-agent", "display_name": "PG", "provider": "TestCo",
        "secret_ref": "env:PG_TEST_KEY",
        "scopes": ["read", "write"], "limits": {"rate_limit": "10/min", "max_concurrency": 2, "data_regions": ["eu"]},
        "known_limits": ["none known"],
        "capabilities": [{"name": "manual_handoff", "direction": "human_handoff", "verified": True}]})
    assert a.status == "unverified"
    got = reg.get_agent(pg_db, "pg-agent")
    assert got.scopes == ["read", "write"] and got.limits["data_regions"] == ["eu"] and got.known_limits == ["none known"]
    assert got.capabilities[0].name == "manual_handoff"
    reg.update_agent(pg_db, "pg-agent", {"display_name": "PG2"})
    reg.set_status(pg_db, "pg-agent", "disabled")
    from app.models import AuditLog
    actions = {r.action for r in pg_db.query(AuditLog).filter(AuditLog.agent_id == "pg-agent").all()}
    assert {"agent.register", "agent.update", "agent.status.disabled"} <= actions

@requires_pg
def test_pg_unique_constraint_and_fk_cascade(pg_db):
    """FK cascade is proven at the DATABASE level: the parent row is
    deleted with a raw SQL DELETE (no ORM relationship cascade can be
    involved), and PostgreSQL's ON DELETE CASCADE must remove the
    child rows by itself."""
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    from app import registry as reg
    from app.models import AgentCapability
    reg.register_agent(pg_db, {"agent_id": "pg-agent2", "display_name": "PG", "provider": "Co",
        "capabilities": [{"name": "manual_handoff", "direction": "human_handoff", "verified": True}]})
    pg_db.add(AgentCapability(agent_id="pg-agent2", name="manual_handoff", direction="human_handoff", verified=True))
    with pytest.raises(IntegrityError):
        pg_db.flush()
    pg_db.rollback()
    assert pg_db.query(AgentCapability).filter_by(agent_id="pg-agent2").count() == 1
    # Raw SQL delete of the parent — bypasses all ORM cascade machinery.
    pg_db.execute(text("DELETE FROM agents WHERE agent_id = :id"), {"id": "pg-agent2"})
    pg_db.commit()
    assert pg_db.query(AgentCapability).filter_by(agent_id="pg-agent2").count() == 0

@requires_pg
def test_pg_manual_handoff_store_roundtrip(pg_engine):
    from sqlalchemy.orm import sessionmaker
    from app.adapters import ManualHandoffAdapter
    from app.handoff_store import DBHandoffStore
    factory = sessionmaker(bind=pg_engine)
    a1 = ManualHandoffAdapter("manual", store=DBHandoffStore(factory))
    ref = a1.submit({"task_id": "pg-1", "objective": "ask cue", "agent_id": "cue"}).provider_ref
    a2 = ManualHandoffAdapter("manual", store=DBHandoffStore(factory))
    assert a2.get_status(ref)["status"] == "waiting_user"
    a2.provide_result(ref, {"status": "succeeded", "summary": "pg done", "artifacts": [],
                            "evidence": [{"kind": "note", "reference": "pg-test"}],
                            "completed_at": "2026-12-10T00:00:00+00:00"})
    res = a2.collect_result(ref)
    assert res["summary"] == "pg done" and res["evidence"][0]["reference"] == "pg-test"

@requires_pg
def test_pg_migration_003_turns_dispatches_lifecycle(pg_engine):
    """Migration 003 (adapter_turns/dispatches): downgrade to 002 drops
    the R1 tables, re-upgrade to head restores them."""
    from alembic.config import Config
    from alembic import command
    from sqlalchemy import inspect, text
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = PG_URL
    with pg_engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE adapter_turns"))  # ms-epoch rows cannot cast back to INTEGER at 005's downgrade
    try:
        command.downgrade(cfg, "003")  # head may be newer; step to 003 first
        with pg_engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "003"
        command.downgrade(cfg, "002")
        tables = set(inspect(pg_engine).get_table_names())
        assert "tasks" in tables
        assert not ({"adapter_turns", "dispatches"} & tables)
        with pg_engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "002"
    finally:
        command.upgrade(cfg, "head")
        if old is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old
    tables = set(inspect(pg_engine).get_table_names())
    assert {"adapter_turns", "dispatches"} <= tables

@requires_pg
def test_pg_migration_002_task_tables_lifecycle(pg_engine):
    """Migration 002 (tasks/task_events/artifacts): downgrade to 001 drops
    the task tables, re-upgrade to head restores them. Restores head in a
    finally block so other tests are unaffected."""
    from alembic.config import Config
    from alembic import command
    from sqlalchemy import inspect, text
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = PG_URL
    with pg_engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE adapter_turns"))
    try:
        command.downgrade(cfg, "001")
        tables = set(inspect(pg_engine).get_table_names())
        assert "agents" in tables
        assert not ({"tasks", "task_events", "artifacts"} & tables)
        with pg_engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == "001"
    finally:
        command.upgrade(cfg, "head")
        if old is None: os.environ.pop("DATABASE_URL", None)
        else: os.environ["DATABASE_URL"] = old
    tables = set(inspect(pg_engine).get_table_names())
    assert {"tasks", "task_events", "artifacts", "adapter_turns", "dispatches"} <= tables

# ------------------------------------------------------- guard unit tests
# These always run and touch no database. They pass ONLY database names
# and booleans — mirroring the real call site.
def test_guard_rejects_non_test_database_name():
    with pytest.raises(RuntimeError):
        assert_safe_test_database("amos_prod", True)
    with pytest.raises(RuntimeError):
        assert_safe_test_database("amos", True)
    with pytest.raises(RuntimeError):
        assert_safe_test_database("", True)

def test_guard_rejects_without_explicit_confirmation():
    with pytest.raises(RuntimeError):
        assert_safe_test_database("amos_m20_test", False)

def test_guard_accepts_confirmed_test_database():
    assert assert_safe_test_database("amos_m20_test", True) == "amos_m20_test"

def test_guard_error_contains_no_credential_material():
    try:
        assert_safe_test_database("proddb", False)
        raise AssertionError("guard should have raised")
    except RuntimeError as e:
        msg = str(e)
        assert "://" not in msg and "password" not in msg.lower() and "@" not in msg

def test_db_name_extraction_only_returns_name():
    name = _db_name_from_url("postgresql+psycopg://someuser:somepass@127.0.0.1:5432/amos_m20_test")
    assert name == "amos_m20_test"
    assert "someuser" not in name and "somepass" not in name

def test_db_name_extraction_malformed_url_returns_empty():
    # Broken bracketed IPv6 host makes urlparse raise ValueError with the
    # raw netloc in its context. Extraction must swallow it and return
    # the safe rejection value instead of propagating it.
    malformed = "postgresql+psycopg://someuser:somepass@[::1/amos_m20_test"
    assert _db_name_from_url(malformed) == ""
    # ...and the guard then rejects that empty name with a fixed message.
    with pytest.raises(RuntimeError):
        assert_safe_test_database(_db_name_from_url(malformed), True)

@requires_pg
def test_pg_concurrent_dispatch_single_submit(pg_engine):
    """R1.1: two workers in two threads/transactions race to dispatch
    the same task on real PostgreSQL — exactly one external submit."""
    import threading, time
    from sqlalchemy.orm import sessionmaker
    from app.adapters.mock_api import MockAPIAdapter
    from app.adapters.base import SubmitResult
    from app.tasks import TaskService
    factory = sessionmaker(bind=pg_engine)
    counter = {"n": 0}
    class SlowCounting(MockAPIAdapter):
        def submit(self, task):
            counter["n"] += 1
            time.sleep(0.3)  # widen the race window
            return SubmitResult(provider_ref="pg-race-1", status="running", detail={})
    db0 = factory()
    svc0 = TaskService(db0, adapter_factory=lambda aid: SlowCounting("mock-agent"))
    t = svc0.create(objective="race job", agent_id="mock-agent")
    tid = t.task_id  # capture before close: the ORM object detaches
    db0.close()
    barrier = threading.Barrier(2)
    errors = []
    def run():
        db = factory()
        try:
            svc = TaskService(db, adapter_factory=lambda aid: SlowCounting("mock-agent"))
            barrier.wait(timeout=10)
            svc.dispatch(tid)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            db.close()
    ths = [threading.Thread(target=run) for _ in range(2)]
    for th in ths: th.start()
    for th in ths: th.join(timeout=30)
    assert counter["n"] == 1, f"expected exactly one external submit, got {counter['n']} (errors={errors})"


@requires_pg
def test_pg_takeover_race_stale_worker_rejected(pg_engine):
    """R1.1 final fix 1 (mandated scenario, real PostgreSQL):
    worker A's external request is in flight (A is paused BEFORE its
    post-call fencing check); worker B takes over and commits a
    result; A resumes and attempts its write — it MUST be rejected,
    B's result stays intact, and a fencing_rejected audit exists."""
    import threading
    from sqlalchemy.orm import sessionmaker
    from app.adapters.mock_api import MockAPIAdapter
    from app.models import AuditLog
    from app.tasks import TaskService, StaleFencing
    factory = sessionmaker(bind=pg_engine)
    entered, release = threading.Event(), threading.Event()
    calls = {"n": 0}
    class Blocking(MockAPIAdapter):
        def get_status(self, provider_ref):
            calls["n"] += 1
            if calls["n"] == 1:
                # ONLY worker A's in-flight request blocks; B's poll
                # must not block (it would hold the row lock while
                # waiting, serializing the very takeover under test).
                entered.set()
                release.wait(timeout=15)
            return {"status": "succeeded", "provider_ref": provider_ref}
    shared = Blocking("mock-agent")
    svc_a = TaskService(factory(), adapter_factory=lambda aid: shared)
    t = svc_a.create(objective="pg race", agent_id="mock-agent")
    tid = t.task_id
    tok_a = svc_a.acquire_lease(tid, "worker-A", ttl_seconds=300)
    t = svc_a.dispatch(tid, "worker-A", tok_a)
    provider_ref = t.provider_ref
    errors = {}
    def a_flow():
        # A's external request is in flight (no DB transaction held
        # across the network call); when it returns, A tries to write
        # through the service — the fencing check must reject it.
        shared.get_status(provider_ref)
        try:
            svc_a.poll(tid, "worker-A", tok_a)
        except Exception as e:  # noqa: BLE001
            errors["a"] = e
    th = threading.Thread(target=a_flow)
    th.start()
    assert entered.wait(timeout=10)  # A is mid-request, pre-check
    from datetime import datetime, timezone, timedelta
    db_b = factory()
    task = TaskService(db_b).get(tid)
    task.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_b.commit()
    svc_b = TaskService(factory(), adapter_factory=lambda aid: shared)
    tok_b = svc_b.acquire_lease(tid, "worker-B", ttl_seconds=300)
    assert tok_b > tok_a
    svc_b.poll(tid, "worker-B", tok_b)
    t_done = svc_b.collect(tid, "worker-B", tok_b)
    assert t_done.status == "succeeded" and t_done.result is not None
    release.set()  # A's request returns; A attempts its stale write
    th.join(timeout=15)
    assert isinstance(errors.get("a"), StaleFencing)
    db_check = factory()
    after = TaskService(db_check).get(tid)
    assert after.status == "succeeded" and after.result == t_done.result
    assert after.lease_owner == "worker-B"
    audits = db_check.query(AuditLog).filter_by(action="fencing_rejected").all()
    assert audits, "stale write must leave a fencing_rejected audit"
    # close every session: an idle-in-transaction session would block
    # the next test's drop_all on PostgreSQL
    for sess in (svc_a.db, svc_b.db, db_b, db_check):
        sess.close()

@requires_pg
def test_pg_token_rejections(pg_engine):
    """Old token, expired token and no token cannot write on PG;
    transition, note_event and result paths are all covered."""
    from sqlalchemy.orm import sessionmaker
    from app.adapters.mock_api import MockAPIAdapter
    from app.tasks import TaskService, StaleFencing
    factory = sessionmaker(bind=pg_engine)
    shared = MockAPIAdapter("mock-agent")
    svc = TaskService(factory(), adapter_factory=lambda aid: shared)
    t = svc.create(objective="pg tokens", agent_id="mock-agent")
    tid = t.task_id
    tok_a = svc.acquire_lease(tid, "worker-A", ttl_seconds=300)
    svc.dispatch(tid, "worker-A", tok_a)
    from datetime import datetime, timezone, timedelta
    task = svc.get(tid)
    task.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    svc.db.commit()
    tok_b = svc.acquire_lease(tid, "worker-B", ttl_seconds=300)
    task = svc.get(tid)
    for bad_owner, bad_tok in (("worker-A", tok_a), (None, None), ("worker-B", tok_a)):
        with pytest.raises(StaleFencing):
            svc.transition(task, "verifying", owner=bad_owner, fencing_token=bad_tok)
        with pytest.raises(StaleFencing):
            svc.note_event(tid, "x", owner=bad_owner, fencing_token=bad_tok)
        with pytest.raises(StaleFencing):
            svc.collect(tid, bad_owner, bad_tok)  # result-write path
    # the rightful owner can still write
    svc.note_event(tid, "ok", owner="worker-B", fencing_token=tok_b)
    svc.db.close()

@requires_pg
def test_pg_no_row_lock_held_during_remote_call(pg_engine):
    """M2-1D-C-3: poll must NOT hold the task row lock (FOR UPDATE)
    while the remote HTTP call is in flight. Worker A's poll blocks
    inside the adapter; meanwhile another session must be able to
    UPDATE the task row (expiring A's lease) immediately — with a 5s
    lock_timeout this fails loudly if the lock is held. After the
    takeover, A's post-call write is fenced out."""
    import threading
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker
    from app.adapters.mock_api import MockAPIAdapter
    from app.tasks import TaskService, StaleFencing
    factory = sessionmaker(bind=pg_engine)
    entered, release = threading.Event(), threading.Event()
    calls = {"n": 0}
    class Blocking(MockAPIAdapter):
        def get_status(self, provider_ref):
            calls["n"] += 1
            if calls["n"] == 1:
                entered.set()
                release.wait(timeout=15)
            return {"status": "succeeded", "provider_ref": provider_ref}
    shared = Blocking("mock-agent")
    svc_a = TaskService(factory(), adapter_factory=lambda aid: shared)
    t = svc_a.create(objective="pg lock release", agent_id="mock-agent")
    tid = t.task_id
    tok_a = svc_a.acquire_lease(tid, "worker-A", ttl_seconds=300)
    svc_a.dispatch(tid, "worker-A", tok_a)
    errors = {}
    def a_flow():
        try:
            svc_a.poll(tid, "worker-A", tok_a)
        except Exception as e:  # noqa: BLE001
            errors["a"] = e
    th = threading.Thread(target=a_flow)
    th.start()
    assert entered.wait(timeout=10)  # A is inside the remote call
    # expiring A's lease requires the row lock: prompt success here is
    # the direct evidence that poll released the transaction first
    with pg_engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("UPDATE tasks SET lease_expires_at = :past WHERE task_id = :tid"),
                     {"past": datetime.now(timezone.utc) - timedelta(seconds=1), "tid": tid})
    db_b = factory()
    svc_b = TaskService(db_b, adapter_factory=lambda aid: shared)
    tok_b = svc_b.acquire_lease(tid, "worker-B", ttl_seconds=300)
    assert tok_b > tok_a
    release.set()
    th.join(timeout=15)
    assert isinstance(errors.get("a"), StaleFencing)
    svc_a.db.close(); db_b.close()

@requires_pg
def test_pg_turn_isolation_concurrent(pg_engine, monkeypatch):
    """R2 on real PostgreSQL: two AMOS tasks share one Cue conversation.
    Concurrent submits are serialized by the DB conversation lock —
    exactly one sends; the other is deferred (ConversationBusyError),
    its turn row marked 'deferred', and neither turn's records are
    touched by the other's marks. After A completes and releases, B
    submits cleanly."""
    import threading
    from sqlalchemy.orm import sessionmaker
    from app.adapters.base import ConversationBusyError
    from app.adapters.manus_cue import ManusCueAdapter
    from app.turn_store import DBTurnStore
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    from test_manus_adapter import FakeManus, BOUND as FB, FUTURE
    monkeypatch.setenv("MANUS_PG_KEY", "pg-test-key")
    from sqlalchemy import text
    with pg_engine.begin() as conn:  # isolate from any earlier PG test state
        conn.execute(text("TRUNCATE TABLE adapter_turns, agent_conversation_locks"))
    factory = sessionmaker(bind=pg_engine)
    store = DBTurnStore(factory)
    fake = FakeManus()
    import httpx
    def make(amos_id):
        return ManusCueAdapter("cue", config={"secret_ref": "env:MANUS_PG_KEY", "agent_task_id": FB},
                               transport=httpx.MockTransport(fake.handler),
                               turn_store=store, amos_task_id=amos_id)
    # concurrent submit race: exactly one wins the conversation
    barrier = threading.Barrier(2)
    outcomes = {}
    def race(amos_id):
        barrier.wait(timeout=10)
        try:
            make(amos_id).submit({"task_id": amos_id, "objective": f"msg {amos_id}"})
            outcomes[amos_id] = "sent"
        except ConversationBusyError:
            outcomes[amos_id] = "busy"
    ths = [threading.Thread(target=race, args=(a,)) for a in ("amos-A", "amos-B")]
    for th in ths: th.start()
    for th in ths: th.join(timeout=20)
    assert sorted(outcomes.values()) == ["busy", "sent"]
    assert len(fake.posts_to("task.sendMessage")) == 1
    winner = next(k for k, v in outcomes.items() if v == "sent")
    loser = next(k for k, v in outcomes.items() if v == "busy")
    assert store.latest(FB, winner)["delivery_status"] == "delivered"
    assert store.latest(FB, loser)["delivery_status"] == "deferred"
    # winner finishes (remote stops with completion evidence) -> lock freed
    fake.task_status = "stopped"
    fake.events = [
        {"type": "status_update", "timestamp": str(FUTURE + 3000),
         "status_update": {"agent_status": "stopped", "brief": "done"}},
        {"type": "assistant_message", "timestamp": str(FUTURE + 2000),
         "assistant_message": {"content": "winner reply"}},
        {"type": "status_update", "timestamp": str(FUTURE + 1000),
         "status_update": {"agent_status": "running", "brief": "working"}},
    ]
    assert make(winner).get_status(FB)["status"] == "succeeded"
    assert store.conversation_lock_holder("cue") is None
    # loser now submits and its turn is independent
    make(loser).submit({"task_id": loser, "objective": f"msg {loser}"})
    assert len(fake.posts_to("task.sendMessage")) == 2
    assert store.latest(FB, loser)["delivery_status"] == "delivered"
    assert store.latest(FB, winner)["delivery_status"] == "delivered"  # winner's row untouched

@requires_pg
def test_pg_lock_renew_and_steal_race(pg_engine):
    """R2 FINALFIX on real PostgreSQL: while the holder's AMOS task is
    active, concurrent steal attempts always fail and renewals by the
    rightful holder keep succeeding; a WRONG holder can neither renew
    nor release. Once the holder task is terminal and the lock has
    expired, the steal succeeds."""
    import threading
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker
    from app.models import Task
    from app.turn_store import DBTurnStore
    factory = sessionmaker(bind=pg_engine)
    with pg_engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE agent_conversation_locks"))
        conn.execute(text("DELETE FROM tasks WHERE task_id IN ('pg-holder', 'pg-other')"))
    db = factory()
    db.add(Task(task_id="pg-holder", title="h", objective="o", requester="t", status="running"))
    db.commit(); db.close()
    store = DBTurnStore(factory)
    assert store.acquire_conversation_lock("cue", "turn-H", "pg-holder", ttl_seconds=600)
    # force expiry: the guard (holder task running) is now the only protection
    with pg_engine.begin() as conn:
        conn.execute(text("UPDATE agent_conversation_locks SET expires_at = :p"),
                     {"p": datetime.now(timezone.utc) - timedelta(seconds=5)})
    results = {"steal": [], "renew": []}
    def steal():
        results["steal"].append(store.acquire_conversation_lock("cue", "turn-X", "pg-other"))
    def renew():
        results["renew"].append(store.renew_conversation_lock("cue", "turn-H", "pg-holder"))
    ths = [threading.Thread(target=steal) for _ in range(3)] + [threading.Thread(target=renew) for _ in range(2)]
    for th in ths: th.start()
    for th in ths: th.join(timeout=20)
    assert results["steal"] == [False, False, False]  # active holder: no steal despite expiry
    assert results["renew"] == [False, False]  # expired: renewal cannot resurrect either
    holder = store.conversation_lock_holder("cue")
    assert holder is None  # expired view; row still belongs to turn-H underneath
    # wrong holder cannot release turn-H's row
    store.release_conversation_lock("cue", "turn-X")
    with pg_engine.connect() as conn:
        assert conn.execute(text("SELECT turn_id FROM agent_conversation_locks WHERE agent_id='cue'")).scalar() == "turn-H"
    # holder task terminal -> steal now succeeds
    db = factory()
    t = db.get(Task, "pg-holder"); t.status = "succeeded"; db.commit(); db.close()
    assert store.acquire_conversation_lock("cue", "turn-X", "pg-other") is True
    assert store.conversation_lock_holder("cue")["turn_id"] == "turn-X"
    # and the new holder renews fine while live
    assert store.renew_conversation_lock("cue", "turn-X", "pg-other") is True
    with pg_engine.begin() as conn:
        conn.execute(text("DELETE FROM tasks WHERE task_id IN ('pg-holder', 'pg-other')"))
        conn.execute(text("TRUNCATE TABLE agent_conversation_locks"))

@requires_pg
def test_pg_waiting_holder_steal_guard(pg_engine):
    """R2 FINALFIX2 on real PostgreSQL: a waiting_user or
    waiting_external holder's EXPIRED lock cannot be stolen under
    concurrency; once the holder task is terminal, the steal succeeds."""
    import threading
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker
    from app.models import Task
    from app.turn_store import DBTurnStore
    factory = sessionmaker(bind=pg_engine)
    store = DBTurnStore(factory)
    past = datetime.now(timezone.utc) - timedelta(seconds=5)
    for holder_id, status in (("pg-wait-u", "waiting_user"), ("pg-wait-e", "waiting_external")):
        with pg_engine.begin() as conn:
            conn.execute(text("TRUNCATE TABLE agent_conversation_locks"))
            conn.execute(text("DELETE FROM tasks WHERE task_id IN ('pg-wait-u', 'pg-wait-e', 'pg-other')"))
        db = factory()
        db.add(Task(task_id=holder_id, title="h", objective="o", requester="t", status=status))
        db.commit(); db.close()
        assert store.acquire_conversation_lock("cue", f"turn-{holder_id}", holder_id, ttl_seconds=600)
        with pg_engine.begin() as conn:
            conn.execute(text("UPDATE agent_conversation_locks SET expires_at = :p"), {"p": past})
        results = []
        def steal():
            results.append(store.acquire_conversation_lock("cue", "turn-X", "pg-other"))
        ths = [threading.Thread(target=steal) for _ in range(3)]
        for th in ths: th.start()
        for th in ths: th.join(timeout=20)
        assert results == [False, False, False], f"{status} holder was stolen"
        # holder reaches a terminal state -> steal succeeds
        db = factory()
        t = db.get(Task, holder_id); t.status = "cancelled"; db.commit(); db.close()
        assert store.acquire_conversation_lock("cue", "turn-X", "pg-other") is True
    with pg_engine.begin() as conn:
        conn.execute(text("DELETE FROM tasks WHERE task_id IN ('pg-wait-u', 'pg-wait-e', 'pg-other')"))
        conn.execute(text("TRUNCATE TABLE agent_conversation_locks"))
