"""Provisional marker gate is Cue-specific (review S1 blocking 1)."""
from app import registry as reg
from app.coordinator import Coordinator
from app.models import Task
from app.worker import is_provisional_marker_task

MARKER = ("[AMOS-CUE-VERIFY-0123456789ab] Reply with exactly this marker "
          "and one short sentence confirming you received this task via AMOS. "
          "Do not use tools, do not browse, do not create files.")

def _register(db, agent_id):
    reg.register_agent(db, {"agent_id": agent_id, "display_name": agent_id,
                            "provider": "test", "adapter_type": "rest",
                            "auth_method": "api_key", "data_region": "local",
                            "capabilities": [{"name": "submit",
                                              "direction": "inbound_to_agent",
                                              "verified": False,
                                              "supports_status": True,
                                              "supports_result": True,
                                              "supports_cancel": True,
                                              "evidence_url": "https://example.com/docs"}]})
    reg.set_status(db, agent_id, "configured")

def test_other_agent_cannot_use_provisional_plan(db):
    _register(db, "not-cue")
    out = Coordinator(db).plan(MARKER, required_agents=["not-cue"])
    assert out["status"] == "blocked"
    assert "not-cue" not in out["selected"]

def test_cue_can_use_provisional_plan(db):
    _register(db, "cue")
    out = Coordinator(db).plan(MARKER, required_agents=["cue"])
    assert out["selected"] == ["cue"]

def test_other_agent_not_provisional_worker_task(db):
    _register(db, "not-cue")
    task = Task(task_id="t1", objective=MARKER, agent_id="not-cue", status="queued")
    db.add(task); db.commit()
    assert is_provisional_marker_task(db, task) is False

def test_cue_is_provisional_worker_task(db):
    _register(db, "cue")
    task = Task(task_id="t2", objective=MARKER, agent_id="cue", status="queued")
    db.add(task); db.commit()
    assert is_provisional_marker_task(db, task) is True
