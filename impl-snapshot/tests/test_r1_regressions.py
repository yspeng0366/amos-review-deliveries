"""M2-FINAL-R1 regression tests — one or more per mandated scenario.

All external HTTP is faked (httpx.MockTransport / fake Redis / fake
MinIO transport). No real Manus API, no credits, no real credentials.
"""
import hashlib, time
import httpx, pytest
from sqlalchemy.orm import sessionmaker

from app import registry as reg
from app.adapters import ManusCueAdapter
from app.adapters.base import BaseAdapter as Adapter, SubmitResult
from app.adapters.mock_api import MockAPIAdapter
from app.artifacts import ArtifactService
from app.coordinator import Coordinator
from app.db import engine, SessionLocal
from app.queue import InMemoryQueue, RedisStreamsQueue
from app.storage import MinioStorage
from app.tasks import TaskService, StaleFencing
from app.turn_store import DBTurnStore
from app.worker import is_safe_ack, process_task
from test_manus_adapter import FakeManus, ev, KEY, BOUND

@pytest.fixture()
def turn_store():
    return DBTurnStore(SessionLocal)

def _adapter(fake, store):
    return ManusCueAdapter("cue", config={"secret_ref": "env:MANUS_TEST_KEY", "agent_task_id": BOUND},
                           transport=httpx.MockTransport(fake.handler), turn_store=store)

@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("MANUS_TEST_KEY", KEY)

def _finished(marker, base=1000):
    return [
        ev("status_update", marker + base + 2000, status_update={"agent_status": "stopped", "brief": "done"}),
        ev("assistant_message", marker + base + 1000, assistant_message={"content": "Done: 42."}),
        ev("status_update", marker + base, status_update={"agent_status": "running", "brief": "working"}),
    ]

# --- 1. Adapter rebuild after dispatch still attributes completion ----------
def test_rebuilt_adapter_recovers_turn(turn_store):
    fake = FakeManus()
    a1 = _adapter(fake, turn_store)
    r = a1.submit({"task_id": "amos-1", "objective": "hi"})
    assert r.status == "running"
    marker = turn_store.latest(BOUND)["submitted_ms"]
    fake.task_status = "stopped"
    fake.events = _finished(marker)
    a2 = _adapter(fake, turn_store)  # brand-new instance, same DB store
    assert a2.get_status(BOUND)["status"] == "succeeded"
    env = a2.collect_result(BOUND)
    assert env["status"] == "succeeded" and env["task_id"] == "amos-1"

# --- 2. Submit timeout: intent persisted; restart does not resend -----------
def test_submit_timeout_persists_unknown_and_blocks_resend(db, turn_store):
    fake = FakeManus()
    fake.fail = {"task.sendMessage": ("timeout",)}
    a1 = _adapter(fake, turn_store)
    r = a1.submit({"task_id": "amos-2", "objective": "hi"})
    assert r.status == "outcome_unknown"
    turn = turn_store.latest(BOUND)
    assert turn and turn["delivery_status"] == "outcome_unknown"  # intent survived the timeout
    # Task-level: dispatch record prevents a second submit after "restart"
    sends = {"n": 0}
    class CountingAdapter(MockAPIAdapter):
        def submit(self, task):
            sends["n"] += 1
            return SubmitResult(provider_ref="x", status="outcome_unknown", detail={})
    svc = TaskService(db, adapter_factory=lambda aid: CountingAdapter("mock-agent"))
    t = svc.create(objective="job", agent_id="mock-agent")
    svc.dispatch(t.task_id)
    t2 = svc.dispatch(t.task_id)  # duplicate dispatch after restart
    assert sends["n"] == 1 and t2.status == "unknown"

# --- 3. Events created while the request is in flight are attributed --------
def test_in_flight_events_attributed(turn_store):
    fake = FakeManus()
    inner = fake.handler
    def handler(request):
        if request.url.path.endswith("task.sendMessage"):
            now = int(time.time() * 1000)  # events born DURING the request
            fake.events = [
                ev("status_update", now + 2, status_update={"agent_status": "stopped", "brief": "done"}),
                ev("assistant_message", now + 1, assistant_message={"content": "Done in flight."}),
                ev("status_update", now, status_update={"agent_status": "running", "brief": "go"}),
            ]
            fake.task_status = "stopped"
        return inner(request)
    a = ManusCueAdapter("cue", config={"secret_ref": "env:MANUS_TEST_KEY", "agent_task_id": BOUND},
                        transport=httpx.MockTransport(handler), turn_store=turn_store)
    assert a.submit({"task_id": "amos-3", "objective": "hi"}).status == "running"
    assert a.get_status(BOUND)["status"] == "succeeded"

# --- 4. Disorderly events never misjudge success -----------------------------
def test_disordered_and_missing_timestamps(turn_store):
    fake = FakeManus()
    a = _adapter(fake, turn_store)
    a.submit({"task_id": "amos-4", "objective": "hi"})
    marker = turn_store.latest(BOUND)["submitted_ms"]
    fake.task_status = "stopped"
    events = _finished(marker)
    fake.events = [events[2], events[0], events[1]]  # shuffled order
    assert a.get_status(BOUND)["status"] == "succeeded"  # adapter re-sorts by timestamp
    # completion event loses its timestamp -> cannot be evidence
    broken = _finished(marker)
    del broken[0]["timestamp"]
    fake.events = broken
    assert a.get_status(BOUND)["status"] == "unknown"
    # duplicate timestamps everywhere -> newest is ambiguous -> no success
    dup = [dict(e, timestamp=str(marker + 5000)) for e in _finished(marker)]
    fake.events = dup
    assert a.get_status(BOUND)["status"] in ("unknown", "running")

# --- 5. Paginated collect agrees with get_status ------------------------------
def test_pagination_consistency(turn_store):
    fake = FakeManus()
    a = _adapter(fake, turn_store)
    a.submit({"task_id": "amos-5", "objective": "hi"})
    marker = turn_store.latest(BOUND)["submitted_ms"]
    events = _finished(marker)
    fake.task_status = "stopped"
    fake.msg_pages = [([events[0], events[1]], "1"), ([events[2]], None)]
    assert a.get_status(BOUND)["status"] == "succeeded"      # first page only
    env = a.collect_result(BOUND)                              # all pages
    assert env["status"] == "succeeded"

# --- 6/7/8/9. Dispatch idempotency, lease race, fencing integrity ------------
def _counting_factory(counter):
    class CountingAdapter(MockAPIAdapter):
        def submit(self, task):
            counter["n"] += 1
            return super().submit(task)
    return lambda aid: CountingAdapter("mock-agent")

def test_double_dispatch_submits_once(db):
    counter = {"n": 0}
    svc = TaskService(db, adapter_factory=_counting_factory(counter))
    t = svc.create(objective="job", agent_id="mock-agent")
    svc.dispatch(t.task_id)
    svc.dispatch(t.task_id)
    assert counter["n"] == 1

def test_two_workers_one_submitter(db):
    counter = {"n": 0}
    factory = _counting_factory(counter)
    svc1, svc2 = TaskService(db, adapter_factory=factory), TaskService(db, adapter_factory=factory)
    t = svc1.create(objective="job", agent_id="mock-agent")
    tok = svc1.acquire_lease(t.task_id, "worker-A")
    with pytest.raises(StaleFencing):  # lease conflict is a fencing rejection
        svc2.acquire_lease(t.task_id, "worker-B")
    svc1.dispatch(t.task_id, "worker-A", tok)
    svc1.release_lease(t.task_id, "worker-A", tok)
    tok2 = svc2.acquire_lease(t.task_id, "worker-B")
    svc2.dispatch(t.task_id, "worker-B", tok2)  # dispatch record dedupes
    assert counter["n"] == 1

def test_expired_lease_rejects_old_worker(db):
    svc = TaskService(db, adapter_factory=lambda aid: MockAPIAdapter("mock-agent"))
    t = svc.create(objective="job", agent_id="mock-agent")
    tok = svc.acquire_lease(t.task_id, "worker-A", ttl_seconds=300)
    svc.dispatch(t.task_id, "worker-A", tok)
    # force expiry without a new owner taking over
    task = svc.get(t.task_id)
    from datetime import datetime, timezone, timedelta
    task.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    with pytest.raises(StaleFencing):
        svc.poll(t.task_id, "worker-A", tok)

def test_no_token_write_cannot_bypass_lease(db):
    svc = TaskService(db, adapter_factory=lambda aid: MockAPIAdapter("mock-agent"))
    t = svc.create(objective="job", agent_id="mock-agent")
    svc.acquire_lease(t.task_id, "worker-A")
    with pytest.raises(StaleFencing):
        svc.dispatch(t.task_id)  # no owner/token while a lease is held

# --- 10/11. Coordinator: running children, re-entry ---------------------------
class _RunningAdapter(Adapter):
    adapter_type = "mock"
    def __init__(self):
        super().__init__("runner")
        self.submits = 0
    def discover_capabilities(self): return {}
    def authorize(self): return {"status": "authorized"}
    def revoke(self): return {"status": "revoked_local"}
    def health_check(self): return {"status": "healthy"}
    def submit(self, task):
        self.submits += 1
        return SubmitResult(provider_ref="run-1", status="running", detail={})
    def get_status(self, ref): return {"status": "running", "provider_ref": ref}
    def collect_result(self, ref): return {"status": "running", "provider_ref": ref}
    def cancel(self, ref): return {"status": "cancelled", "provider_ref": ref}
    def continue_task(self, ref, user_input): return {"status": "running", "provider_ref": ref}

def _verified_agent(db, agent_id="runner"):
    reg.register_agent(db, {"agent_id": agent_id, "display_name": "Runner",
                            "provider": "test", "adapter_type": "rest", "auth_method": "none",
                            "data_region": "local",
                            "capabilities": [{"name": "submit", "direction": "inbound_to_agent",
                                              "verified": True, "supports_status": True,
                                              "supports_result": True, "supports_cancel": True,
                                              "evidence_url": "https://example.com/docs"}]})
    reg.set_status(db, agent_id, "configured")

def test_coordinator_running_child_not_failed(db):
    _verified_agent(db)
    co = Coordinator(db, task_service=TaskService(db, adapter_factory=lambda aid: _RunningAdapter()))
    out = co.plan("long job", required_agents=["runner"])
    res = co.run(out["parent_task_id"])
    assert res["status"] == "running"  # NOT failed
    assert co.svc.get(out["parent_task_id"]).status == "running"

def test_coordinator_run_reentry_no_redispatch(db):
    _verified_agent(db)
    adapter = _RunningAdapter()
    co = Coordinator(db, task_service=TaskService(db, adapter_factory=lambda aid: adapter))
    out = co.plan("long job", required_agents=["runner"])
    co.run(out["parent_task_id"])
    children_before = len(co.svc.children(out["parent_task_id"]))
    co.run(out["parent_task_id"])  # re-entry
    assert adapter.submits == 1
    assert len(co.svc.children(out["parent_task_id"])) == children_before

# --- 12. Unverified / degraded agents are gated --------------------------------
def test_degraded_verified_agent_excluded(db):
    _verified_agent(db, "deg-one")
    reg.set_status(db, "deg-one", "degraded")
    co = Coordinator(db)
    out = co.plan("job", required_agents=["deg-one"])
    assert out["status"] == "blocked"
    assert any("degraded" in p for p in out["problems"])

# --- 13. MinIO selected by configuration and used by the service ---------------
def test_minio_backend_selected_and_used(db, monkeypatch):
    store = {}
    def handler(request):
        key = request.url.path.rsplit("/", 1)[-1]
        if request.method == "PUT":
            store[key] = request.content
            return httpx.Response(200, request=request)
        if request.method == "GET":
            return httpx.Response(200, content=store.get(key, b""), request=request)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store else 404, request=request)
        return httpx.Response(200, request=request)
    fake_minio = MinioStorage("http://minio:9000", "b", "ak", "sk",
                              transport=httpx.MockTransport(handler))
    monkeypatch.setenv("MINIO_ENDPOINT", "http://minio:9000")
    import app.artifacts as artifacts_mod
    monkeypatch.setattr(artifacts_mod.MinioStorage, "from_env",
                        classmethod(lambda cls: fake_minio))
    svc = ArtifactService(db)  # no explicit storage: env must select MinIO
    assert isinstance(svc.storage, MinioStorage)
    art = svc.register_bytes(task_id=None, agent_id="a", filename="f.bin",
                             media_type="application/octet-stream", data=b"payload")
    assert svc.read_bytes(art.artifact_id) == b"payload"
    assert svc.verify(art.artifact_id).sha256 == hashlib.sha256(b"payload").hexdigest()

# --- 14/15. Redis pending recovery + ack policy ---------------------------------
class FakeRedis:
    def __init__(self):
        self.entries = {}   # entry_id -> fields
        self.pending = {}   # entry_id -> {"consumer":..., "idle": ms}
        self.acked = []
        self._seq = 0
    def xadd(self, stream, fields):
        self._seq += 1
        eid = f"{self._seq}-0"
        self.entries[eid] = dict(fields)
        return eid
    def xgroup_create(self, *a, **k): return True
    def xreadgroup(self, group, consumer, streams, count=1, block=0):
        for eid, fields in self.entries.items():
            if eid not in self.pending and eid not in self.acked:
                self.pending[eid] = {"consumer": consumer, "idle": 0}
                return [("amos:tasks", [(eid, fields)])]
        return []
    def xack(self, stream, group, entry_id):
        self.acked.append(entry_id)
        self.pending.pop(entry_id, None)
        return 1
    def xpending_range(self, stream, group, min="-", max="+", count=10):
        return [{"message_id": eid, "consumer": p["consumer"],
                 "time_since_delivered": p["idle"]} for eid, p in self.pending.items()]
    def xclaim(self, stream, group, consumer, min_idle_time=0, message_ids=None):
        out = []
        for eid in message_ids or []:
            if eid in self.pending:
                self.pending[eid] = {"consumer": consumer, "idle": 0}
                out.append((eid, self.entries[eid]))
        return out

def test_redis_pending_recovery_after_crash():
    fake = FakeRedis()
    qa = RedisStreamsQueue(fake, consumer="worker-A")
    qb = RedisStreamsQueue(fake, consumer="worker-B")
    qa.enqueue("task-77")
    assert qa.dequeue(timeout=0.1) == "task-77"   # A takes it, then "crashes" (no ack)
    eid = next(iter(fake.pending))
    fake.pending[eid]["idle"] = 999999             # long idle
    assert qb.claim_pending(min_idle_ms=60000) == ["task-77"]  # B recovers it
    qb.ack("task-77")
    assert eid in fake.acked

def test_ack_policy_safe_points_only():
    for ok in ("succeeded", "partial", "failed", "cancelled", "timed_out",
               "waiting_user", "waiting_external", "missing"):
        assert is_safe_ack(ok)
    for bad in ("running", "dispatched", "queued", "verifying", "draft"):
        assert not is_safe_ack(bad)
    # unknown is resumable poll/collect work when it carries a
    # provider_ref: acking it stranded real Cue tasks (2026-12-11).
    # Only a proven no-provider_ref unknown is safe-acked (no spin).
    assert not is_safe_ack("unknown")
    assert not is_safe_ack("unknown", has_provider_ref=True)
    assert is_safe_ack("unknown", has_provider_ref=False)

def test_worker_failure_does_not_lose_task(db):
    def boom(aid):
        raise RuntimeError("adapter factory exploded")
    svc_task = TaskService(db, adapter_factory=boom)
    t = svc_task.create(objective="job", agent_id="mock-agent")
    with pytest.raises(RuntimeError):
        process_task(db, t.task_id, "worker-A", adapter_factory=boom)  # raises -> caller must NOT ack

# --- 16. API-created task wakes the worker --------------------------------------
def test_api_create_enqueues(db):
    from fastapi.testclient import TestClient
    from app.api import app
    from app.queue import get_queue
    q = get_queue()
    while q.dequeue(timeout=0.01) is not None:
        pass  # drain leftovers from other tests in this process
    client = TestClient(app)
    r = client.post("/tasks", json={"objective": "wake up", "agent_id": "mock-agent"},
                    headers={"Authorization": "Bearer test-admin-token-not-a-real-secret"})
    assert r.status_code == 201
    assert q.dequeue(timeout=1.0) == r.json()["id"]

# --- 17. Full chain keeps provenance + artifact hash ------------------------------
def test_full_chain_provenance_and_hash(db):
    shared = MockAPIAdapter("mock-agent")  # one instance: jobs live in the adapter
    svc = TaskService(db, adapter_factory=lambda aid: shared)
    t = svc.create(objective="chain job", agent_id="mock-agent")
    svc.dispatch(t.task_id)
    t = svc.poll(t.task_id)
    assert t.status == "verifying"
    t = svc.collect(t.task_id)
    assert t.status == "succeeded"
    assert t.result["agent_id"] == "mock-agent" and t.result["provider_ref"] == t.provider_ref
    assert "evidence" in t.result  # result carries its evidence chain
    svc_a = ArtifactService(db)
    art = svc_a.register_bytes(task_id=t.task_id, agent_id="mock-agent",
                               filename="out.txt", media_type="text/plain", data=b"chain-bytes")
    assert art.sha256 == hashlib.sha256(b"chain-bytes").hexdigest()
    assert art.verification_status == "verified"
