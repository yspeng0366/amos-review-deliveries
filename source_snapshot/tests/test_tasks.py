"""Task infrastructure tests: state machine, service lifecycle, leases,
fencing, idempotency, outcome_unknown handling. Mock adapters only."""
import pytest
from app.adapters.mock_api import MockAPIAdapter
from app.adapters.base import SubmitResult
from app.task_state import can_transition, assert_transition, IllegalTransition, is_terminal
from app.tasks import TaskService, StaleFencing

@pytest.fixture()
def shared_mock():
    return MockAPIAdapter("mock-agent")

@pytest.fixture()
def svc(db, shared_mock):
    return TaskService(db, adapter_factory=lambda agent_id: shared_mock)

# --- state machine ---
def test_state_machine_legality():
    assert can_transition("draft", "planned")
    assert can_transition("running", "verifying")
    assert can_transition("unknown", "succeeded")  # recovery after verification
    assert not can_transition("draft", "running")
    assert not can_transition("succeeded", "running")  # terminal never reopens
    with pytest.raises(IllegalTransition):
        assert_transition("succeeded", "failed")
    assert is_terminal("succeeded") and not is_terminal("unknown")

# --- lifecycle with the mock adapter ---
def test_full_mock_lifecycle(svc):
    t = svc.create("write a summary", agent_id="mock-agent")
    assert t.status == "draft"
    t = svc.dispatch(t.task_id)
    assert t.status == "running" and t.provider_ref
    t = svc.poll(t.task_id)
    assert t.status == "verifying"
    t = svc.collect(t.task_id)
    assert t.status == "succeeded"
    assert t.result["protocol_version"] == "1.0"
    assert t.result["summary"].startswith("Mock result")
    assert t.completed_at is not None
    kinds = [e.event_type for e in svc.events(t.task_id)]
    assert "submitted" in kinds and "result_collected" in kinds

def test_mock_failure_lands_failed(svc):
    t = svc.create("MOCK_FAIL please", agent_id="mock-agent")
    svc.dispatch(t.task_id)
    svc.poll(t.task_id)
    t = svc.collect(t.task_id)
    assert t.status == "failed"

def test_idempotency_key_dedupes(svc):
    a = svc.create("same job", agent_id="mock-agent", idempotency_key="key-1")
    b = svc.create("same job", agent_id="mock-agent", idempotency_key="key-1")
    assert a.task_id == b.task_id

def test_cancel_before_dispatch(svc):
    t = svc.create("never sent", agent_id="mock-agent")
    t = svc.cancel(t.task_id)
    assert t.status == "cancelled"

# --- lease & fencing ---
def test_lease_blocks_second_owner(svc):
    t = svc.create("leased", agent_id="mock-agent")
    token = svc.acquire_lease(t.task_id, "worker-a")
    with pytest.raises(StaleFencing):
        svc.acquire_lease(t.task_id, "worker-b")
    svc.release_lease(t.task_id, "worker-a", token)

def test_stale_fencing_rejected_on_write(svc):
    t = svc.create("fenced", agent_id="mock-agent")
    token = svc.acquire_lease(t.task_id, "worker-a")
    with pytest.raises(StaleFencing):
        svc.dispatch(t.task_id, owner="worker-a", fencing_token=token + 99)
    t = svc.dispatch(t.task_id, owner="worker-a", fencing_token=token)
    assert t.status == "running"

# --- outcome_unknown ---
class UnknownAdapter(MockAPIAdapter):
    def submit(self, task):
        return SubmitResult(provider_ref="unk-1", status="outcome_unknown", detail={"note": "timeout"})

def test_outcome_unknown_lands_unknown_not_failed(db):
    svc = TaskService(db, adapter_factory=lambda aid: UnknownAdapter(aid))
    t = svc.create("risky send", agent_id="any")
    t = svc.dispatch(t.task_id)
    assert t.status == "unknown"
    assert t.error["kind"] == "outcome_unknown"
    assert not is_terminal(t.status)  # recoverable, not a failure
