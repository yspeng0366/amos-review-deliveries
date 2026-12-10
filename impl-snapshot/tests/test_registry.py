import pytest
from app import registry as reg
from app.seed_data import SEED_AGENTS

def _one(db, agent_id="test-agent"):
    return reg.register_agent(db, {"agent_id": agent_id, "display_name": "Test", "provider": "TestCo",
        "adapter_type": "manual_handoff", "auth_method": "manual",
        "capabilities": [{"name": "manual_handoff", "direction": "human_handoff", "verified": True}]})

def test_register_starts_unverified(db):
    a = _one(db); assert a.status == "unverified" and a.verified_at is None and a.revision == 1

def test_register_duplicate_rejected(db):
    _one(db)
    with pytest.raises(reg.RegistryError): _one(db)

def test_update_bumps_revision(db):
    _one(db); a = reg.update_agent(db, "test-agent", {"display_name": "Renamed", "product_version": "2.0"})
    assert a.display_name == "Renamed" and a.revision == 2

def test_disable_and_revoke(db):
    _one(db); assert reg.disable_agent(db, "test-agent").status == "disabled"
    assert reg.revoke_agent(db, "test-agent").status == "revoked"
    with pytest.raises(reg.RegistryError): reg.update_agent(db, "test-agent", {"display_name": "x"})

def test_invalid_status_rejected(db):
    _one(db)
    with pytest.raises(reg.RegistryError): reg.set_status(db, "test-agent", "connected-forever")

def test_capabilities_replace(db):
    _one(db)
    a = reg.replace_capabilities(db, "test-agent", [{"name": "submit", "direction": "inbound_to_agent", "verified": False}])
    assert [(c.name, c.verified) for c in a.capabilities] == [("submit", False)]

def test_seed_agents_all_unverified(db):
    for s in SEED_AGENTS:
        reg.register_agent(db, dict(s, capabilities=[dict(c) for c in s["capabilities"]]))
    agents = reg.list_agents(db)
    # 10 since the full-project build: xiaodou is registered as its own
    # agent, independent of doubao (project brief §2 — never merge them).
    assert len(agents) == 10
    assert {a.agent_id for a in agents} == {"muse","doubao","xiaodou","chatgpt","claude","gemini","manus","cue","today","hark"}
    assert all(a.status == "unverified" for a in agents)
    # No machine-API capability may be verified; only manual_handoff may be.
    for a in agents:
        for c in a.capabilities:
            if c.name != "manual_handoff": assert c.verified is False

def test_manifest_schema_validation(db):
    # register_agent internally validates against schemas/agent-manifest.schema.json
    a = _one(db); assert a.agent_id == "test-agent"
