"""Coordinator tests: required-agent enforcement, blocked agents are
never substituted, end-to-end Mock run with provenance-preserving synthesis."""
import pytest
from app import registry as reg
from app.adapters.mock_api import MockAPIAdapter
from app.coordinator import Coordinator, BLOCKED_AGENTS
from app.seed_data import SEED_AGENTS
from app.tasks import TaskService

@pytest.fixture()
def seeded(db):
    for a in SEED_AGENTS:
        reg.register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
    return db

@pytest.fixture()
def coord(seeded):
    shared = MockAPIAdapter("mock-agent")
    return Coordinator(seeded, task_service=TaskService(seeded, adapter_factory=lambda aid: shared))

def test_blocked_agents_registered():
    assert set(BLOCKED_AGENTS) == {"today", "hark", "xiaodou"}

def test_required_blocked_agent_blocks_plan(coord):
    out = coord.plan("ask hark to do research", required_agents=["hark"])
    assert out["status"] == "blocked"
    assert any("hark" in p and "blocked" in p for p in out["problems"])
    parent = coord.svc.get(out["parent_task_id"])
    assert parent.status == "approval_required"  # waits for a human, not re-routed
    assert coord.svc.children(out["parent_task_id"]) == []  # never substituted

def test_required_missing_agent_blocks_plan(coord):
    out = coord.plan("job", required_agents=["no-such-agent"])
    assert out["status"] == "blocked"
    assert any("not registered" in p for p in out["problems"])

def test_xiaodou_is_its_own_agent(coord, seeded):
    ids = {a.agent_id for a in seeded.query(reg.Agent).all()} if hasattr(reg, "Agent") else None
    from app.models import Agent
    ids = {a.agent_id for a in seeded.query(Agent).all()}
    assert "xiaodou" in ids and "doubao" in ids  # independent identities, never merged

def test_cue_seed_binding(coord, seeded):
    from app.models import Agent
    cue = seeded.get(Agent, "cue")
    assert cue.adapter_type == "rest" and cue.auth_method == "api_key"
    assert cue.secret_ref == "env:MANUS_API_KEY"  # reference only, never a value
    assert cue.limits["adapter_config"]["agent_task_id"] == "dTxmctzOmfzDs4dmjLqQ1N"
    assert cue.status == "unverified"  # AMOS-internal run has not happened yet

def _register_verified(db, agent_id="worker-bee"):
    reg.register_agent(db, {"agent_id": agent_id, "display_name": "Worker Bee",
                            "provider": "test", "adapter_type": "rest", "auth_method": "none",
                            "data_region": "local",
                            "capabilities": [{"name": "submit", "direction": "inbound_to_agent",
                                              "verified": True, "supports_status": True,
                                              "supports_result": True, "supports_cancel": True,
                                              "evidence_url": "https://example.com/docs"}]})
    reg.set_status(db, agent_id, "healthy")  # D invariant: verified submit requires healthy

def test_auto_plan_selects_dispatchable(coord, seeded):
    # R1 gate: seed agents are unverified or manual-only, so automatic
    # selection must BLOCK (never auto-select manual handoff, never
    # auto-dispatch an unverified submit capability).
    out = coord.plan("generic job")
    assert out["status"] == "blocked"
    assert "not verified" in out["excluded"]["cue"]
    assert not set(out.get("selected", [])) & set(BLOCKED_AGENTS)
    _register_verified(seeded)
    out2 = coord.plan("generic job")
    assert out2["status"] == "planned" and out2["selected"] == ["worker-bee"]

def test_end_to_end_mock_run(coord, seeded):
    _register_verified(seeded)
    out = coord.plan("summarize the report", required_agents=["worker-bee"])
    assert out["status"] == "planned" and out["children"]
    res = coord.run(out["parent_task_id"])
    assert res["status"] == "succeeded"
    prov = res["synthesis"]["provenance"]
    assert prov and prov[0]["agent_id"] == "worker-bee"
    # R1.1 semantics: a plain Mock result carries NO verification
    # evidence, so it must NOT be reported as verified (the pre-R1.1
    # assertion encoded the exact bug the reviewer flagged).
    assert prov[0]["verification_state"] == "unverified"
    assert prov[0]["verified_result"] is False
    assert res["synthesis"]["verification"]["all_verified"] is False
    parent = coord.svc.get(out["parent_task_id"])
    assert parent.status == "succeeded" and parent.result["aggregate_status"] == "succeeded"

def test_required_unverified_agent_blocks(coord):
    # cue is registered but its submit capability is NOT verified:
    # as a required agent it must block, never be silently substituted.
    out = coord.plan("use cue", required_agents=["cue"])
    assert out["status"] == "blocked"
    assert any("cue" in p and "not verified" in p for p in out["problems"])
    assert coord.svc.children(out["parent_task_id"]) == []
