"""M2-FINAL-R1.1 fault-injection tests.

Covers the three R1.1 fixes through the real TaskService paths:
1. Dispatch crash window (phased intent -> claim -> submit -> record).
2. Lease/fencing write race (stale worker rejected after takeover,
   including after an external call returns).
3. verified_result verification semantics.

All external effects are faked; the database is the real (file) SQLite
used by the suite, and the same code paths run under PostgreSQL in
tests/test_postgres_integration.py.
"""
import threading
import pytest
from sqlalchemy.orm import sessionmaker

from app import registry as reg
from app.adapters.base import BaseAdapter, SubmitResult
from app.adapters.mock_api import MockAPIAdapter
from app.coordinator import Coordinator, verification_state
from app.db import engine
from app.models import AuditLog, DispatchRecord
from app.tasks import TaskService, StaleFencing

Session = sessionmaker(bind=engine)

@pytest.fixture()
def iso(tmp_path):
    """Isolated FILE database with real per-session connections.

    The shared suite engine pools one connection, which cannot model
    transaction isolation between processes; crash/race tests need the
    real thing. (PostgreSQL concurrency is covered separately.)"""
    from sqlalchemy import create_engine
    from app.db import Base
    eng = create_engine(f"sqlite:///{tmp_path}/iso.db")
    Base.metadata.create_all(bind=eng)
    return sessionmaker(bind=eng)

class CountingAdapter(MockAPIAdapter):
    def __init__(self, counter, agent_id="mock-agent"):
        super().__init__(agent_id)
        self.counter = counter
    def submit(self, task):
        self.counter["n"] += 1
        return super().submit(task)

class CommitBomb:
    """Session proxy that raises on the Nth commit — a simulated crash."""
    def __init__(self, real, fail_on):
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "_fail_on", fail_on)
        object.__setattr__(self, "commits", 0)
    def commit(self):
        object.__setattr__(self, "commits", self.commits + 1)
        if self.commits == self._fail_on:
            raise RuntimeError("simulated crash at commit")
        return self._real.commit()
    def __getattr__(self, name):
        return getattr(self._real, name)
    def __setattr__(self, name, value):
        setattr(self._real, name, value)

# ---------------------------------------------------------------- fix 1
def test_crash_after_submit_before_record_update(iso):
    counter = {"n": 0}
    shared = CountingAdapter(counter)
    svc0 = TaskService(iso(), adapter_factory=lambda aid: shared)
    t = svc0.create(objective="job", agent_id="mock-agent")
    # dispatch commits: 1=queued transition, 2=intent(prepared),
    # 3=claim(submitting), then submit runs, 4=first post-submit commit.
    bomb = CommitBomb(iso(), fail_on=4)
    svc1 = TaskService(bomb, adapter_factory=lambda aid: shared)
    with pytest.raises(RuntimeError):
        svc1.dispatch(t.task_id)
    assert counter["n"] == 1  # the external submit DID happen
    bomb._real.close()  # process death releases its connection/locks
    rec = iso().get(DispatchRecord, t.task_id)
    assert rec.submit_status == "submitting"  # durable, not lost
    # "restart": a fresh service recovers — no resubmission, outcome unknown
    svc2 = TaskService(iso(), adapter_factory=lambda aid: shared)
    t2 = svc2.dispatch(t.task_id)
    assert counter["n"] == 1
    assert t2.status == "unknown"
    rec = iso().get(DispatchRecord, t.task_id)
    assert rec.submit_status == "outcome_unknown"
    # and outcome_unknown is never auto-retried
    svc2.dispatch(t.task_id)
    assert counter["n"] == 1

def test_commit_failure_before_external_call(iso):
    counter = {"n": 0}
    shared = CountingAdapter(counter)
    svc0 = TaskService(iso(), adapter_factory=lambda aid: shared)
    t = svc0.create(objective="job", agent_id="mock-agent")
    bomb = CommitBomb(iso(), fail_on=1)  # the very first commit dies
    svc1 = TaskService(bomb, adapter_factory=lambda aid: shared)
    with pytest.raises(RuntimeError):
        svc1.dispatch(t.task_id)
    assert counter["n"] == 0  # external call never happened
    assert iso().get(DispatchRecord, t.task_id) is None

def test_two_sessions_one_intent(iso):
    counter = {"n": 0}
    shared = CountingAdapter(counter)
    svc_a = TaskService(iso(), adapter_factory=lambda aid: shared)
    svc_b = TaskService(iso(), adapter_factory=lambda aid: shared)
    t = svc_a.create(objective="job", agent_id="mock-agent")
    svc_a.dispatch(t.task_id)
    svc_b.dispatch(t.task_id)  # second worker: deduped by the record
    assert counter["n"] == 1

def test_completed_record_dedupes(db):
    counter = {"n": 0}
    shared = CountingAdapter(counter)
    svc = TaskService(db, adapter_factory=lambda aid: shared)
    t = svc.create(objective="job", agent_id="mock-agent")
    svc.dispatch(t.task_id)
    svc.poll(t.task_id)
    t = svc.collect(t.task_id)
    assert t.status == "succeeded"
    rec = db.get(DispatchRecord, t.task_id)
    assert rec.submit_status == "completed"
    svc.dispatch(t.task_id)
    assert counter["n"] == 1

# ---------------------------------------------------------------- fix 2
class BlockingAdapter(MockAPIAdapter):
    """get_status blocks until released — an external call in flight."""
    def __init__(self, entered, release):
        super().__init__("mock-agent")
        self._entered, self._release = entered, release
    def get_status(self, provider_ref):
        self._entered.set()
        self._release.wait(timeout=10)
        return {"status": "succeeded", "provider_ref": provider_ref}

def test_stale_worker_write_rejected_after_takeover(db):
    entered, release = threading.Event(), threading.Event()
    adapter = BlockingAdapter(entered, release)
    svc_a = TaskService(db, adapter_factory=lambda aid: adapter)
    t = svc_a.create(objective="job", agent_id="mock-agent")
    tok_a = svc_a.acquire_lease(t.task_id, "worker-A", ttl_seconds=300)
    svc_a.dispatch(t.task_id, "worker-A", tok_a)
    errors = {}
    def poll_a():
        try:
            svc_a.poll(t.task_id, "worker-A", tok_a)
        except Exception as e:  # noqa: BLE001 - captured for assertion
            errors["a"] = e
    th = threading.Thread(target=poll_a)
    th.start()
    assert entered.wait(timeout=5)  # A's external request is in flight
    # lease expires; worker B takes over with a higher fencing token
    from datetime import datetime, timezone, timedelta
    task = svc_a.get(t.task_id)
    task.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    svc_b = TaskService(db, adapter_factory=lambda aid: MockAPIAdapter("mock-agent"))
    # B uses its own adapter instance sharing the job state via svc_a's
    # adapter is not possible; B drives the same task with a fresh mock
    # whose job map is empty, so B polls to unknown-safe paths instead:
    # what matters is B's lease ownership. Give B the shared adapter too.
    svc_b = TaskService(db, adapter_factory=lambda aid: adapter)
    tok_b = svc_b.acquire_lease(t.task_id, "worker-B", ttl_seconds=300)
    assert tok_b > tok_a
    release.set()  # A's request finally returns "succeeded"
    th.join(timeout=10)
    assert isinstance(errors.get("a"), StaleFencing)  # A's write rejected
    # B's ownership intact; A's attempt changed nothing and was audited
    task = svc_b.get(t.task_id)
    assert task.lease_owner == "worker-B" and task.status == "running"
    audits = db.query(AuditLog).filter_by(action="fencing_rejected").all()
    assert audits and audits[-1].detail["task_id"] == t.task_id

def test_transition_and_note_event_reject_old_token(db):
    svc = TaskService(db, adapter_factory=lambda aid: MockAPIAdapter("mock-agent"))
    t = svc.create(objective="job", agent_id="mock-agent")
    tok_a = svc.acquire_lease(t.task_id, "worker-A", ttl_seconds=300)
    from datetime import datetime, timezone, timedelta
    task = svc.get(t.task_id)
    task.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    svc.acquire_lease(t.task_id, "worker-B", ttl_seconds=300)
    task = svc.get(t.task_id)
    with pytest.raises(StaleFencing):
        svc.transition(task, "queued", owner="worker-A", fencing_token=tok_a)
    with pytest.raises(StaleFencing):
        svc.note_event(t.task_id, "x", owner="worker-A", fencing_token=tok_a)
    with pytest.raises(StaleFencing):
        svc.note_event(t.task_id, "x")  # no credentials under a live lease

def test_expired_lease_untaken_still_rejects(db):
    svc = TaskService(db, adapter_factory=lambda aid: MockAPIAdapter("mock-agent"))
    t = svc.create(objective="job", agent_id="mock-agent")
    tok = svc.acquire_lease(t.task_id, "worker-A", ttl_seconds=300)
    from datetime import datetime, timezone, timedelta
    task = svc.get(t.task_id)
    task.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    with pytest.raises(StaleFencing):
        svc.dispatch(t.task_id, "worker-A", tok)  # expired, nobody took over

# ---------------------------------------------------------------- fix 3
def test_verification_state_derivation():
    assert verification_state(None) == "not_available"
    assert verification_state({}) == "not_available"
    assert verification_state({"summary": "plain text reply", "evidence": []}) == "unverified"
    assert verification_state({"summary": "x", "evidence": [
        {"kind": "note", "reference": "looked fine"}]}) == "unverified"
    # an artifact hash in the envelope is NOT content verification
    assert verification_state({"summary": "x", "artifacts": [
        {"uri": "mock://a", "sha256": "ab" * 32}], "evidence": []}) == "unverified"
    assert verification_state({"summary": "x", "evidence": [
        {"kind": "verification", "reference": "passed:sha256-recompute"}]}) == "verified"
    assert verification_state({"summary": "x", "evidence": [
        {"kind": "verification", "reference": "failed:source-mismatch"}]}) == "failed_verification"

def test_parent_never_upgrades_mixed_verification(db):
    reg.register_agent(db, {"agent_id": "worker-bee", "display_name": "Bee",
                            "provider": "test", "adapter_type": "rest", "auth_method": "none",
                            "data_region": "local",
                            "capabilities": [{"name": "submit", "direction": "inbound_to_agent",
                                              "verified": True, "supports_status": True,
                                              "supports_result": True, "supports_cancel": True,
                                              "evidence_url": "https://example.com/docs"}]})
    reg.set_status(db, "worker-bee", "configured")
    co = Coordinator(db, task_service=TaskService(db, adapter_factory=lambda aid: MockAPIAdapter("mock-agent")))
    out = co.plan("job", required_agents=["worker-bee"])
    parent = co.svc.get(out["parent_task_id"])
    children = co.svc.children(parent.task_id)
    mixed = [
        {"task_id": children[0].task_id, "agent_id": "worker-bee", "status": "succeeded",
         "result": {"summary": "done", "evidence": [
             {"kind": "verification", "reference": "passed:independent-check"}]}, "error": None},
        {"task_id": "ghost", "agent_id": "worker-bee", "status": "succeeded",
         "result": {"summary": "trust me", "evidence": []}, "error": None},
    ]
    res = co.synthesize(parent.task_id, mixed)
    states = res["synthesis"]["verification"]["states"]
    assert states[children[0].task_id] == "verified"
    assert states["ghost"] == "unverified"
    assert res["synthesis"]["verification"]["all_verified"] is False

# ------------------------------------------------------- final-fix addenda
def test_verification_strict_prefix_and_method():
    from app.coordinator import verification_state as vs
    ok = lambda ref: {"summary": "x", "evidence": [{"kind": "verification", "reference": ref}]}
    assert vs(ok("passed:sha256-recompute")) == "verified"
    assert vs(ok("passed:independent-check.v2")) == "verified"
    assert vs(ok("failed:source-mismatch")) == "failed_verification"
    for bad in ("passed:sha256-recompute\n", "failed:source-mismatch\n",
                "passed-malformed", "passedAnything", "passed:", "failed:",
                "passed:UPPER", "passed: has-space", "passed::double",
                "PASSED:ok", "passed:ok:extra", "", "passed:-leading-dash"):
        assert vs(ok(bad)) == "unverified", bad
    # non-string reference must not crash and must not verify
    assert vs({"summary": "x", "evidence": [
        {"kind": "verification", "reference": 42}]}) == "unverified"
    assert vs({"summary": "x", "evidence": [
        {"kind": "verification"}]}) == "unverified"

class QueryBomb:
    """Session proxy whose query() always fails — a DB/lock outage."""
    def __init__(self, real):
        object.__setattr__(self, "_real", real)
    def query(self, *a, **k):
        raise RuntimeError("simulated database failure")
    def __getattr__(self, name):
        return getattr(self._real, name)
    def __setattr__(self, name, value):
        setattr(self._real, name, value)

def test_fencing_fail_closed_on_db_failure(iso):
    svc0 = TaskService(iso(), adapter_factory=lambda aid: MockAPIAdapter("mock-agent"))
    t = svc0.create(objective="job", agent_id="mock-agent")
    svc = TaskService(QueryBomb(iso()), adapter_factory=lambda aid: MockAPIAdapter("mock-agent"))
    task = TaskService(iso()).get(t.task_id)
    with pytest.raises(StaleFencing):
        svc.transition(task, "queued")  # lock/read failure -> rejected, no write
    assert TaskService(iso()).get(t.task_id).status == "draft"  # unchanged

def test_stale_collect_result_write_rejected(iso):
    shared = MockAPIAdapter("mock-agent")
    svc = TaskService(iso(), adapter_factory=lambda aid: shared)
    t = svc.create(objective="job", agent_id="mock-agent")
    tok_a = svc.acquire_lease(t.task_id, "worker-A", ttl_seconds=300)
    svc.dispatch(t.task_id, "worker-A", tok_a)
    from datetime import datetime, timezone, timedelta
    task = svc.get(t.task_id)
    task.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    svc.db.commit()
    tok_b = svc.acquire_lease(t.task_id, "worker-B", ttl_seconds=300)
    svc.poll(t.task_id, "worker-B", tok_b)
    t_done = svc.collect(t.task_id, "worker-B", tok_b)
    assert t_done.status == "succeeded" and t_done.result is not None
    # A now tries to write a (stale) result over B's: rejected, B's kept
    with pytest.raises(StaleFencing):
        svc.collect(t.task_id, "worker-A", tok_a)
    after = svc.get(t.task_id)
    assert after.status == "succeeded" and after.result == t_done.result
