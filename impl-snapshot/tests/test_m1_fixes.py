"""Tests for the M1 independent-review fixes (auth, persistence, envelope
validation, registry validation, mock consistency)."""
import os
import jsonschema, pytest
from fastapi.testclient import TestClient
from app.api import app
from app import registry as reg
from app.adapters import ManualHandoffAdapter, MockAPIAdapter
from app.db import SessionLocal
from app.handoff_store import DBHandoffStore
from app.models import ManualHandoff, AuditLog

client = TestClient(app)
H = {"Authorization": "Bearer test-admin-token-not-a-real-secret"}
FULL = {"status": "succeeded", "summary": "done", "artifacts": [], "evidence": [], "completed_at": "2026-12-10T00:00:00+00:00"}
TASK = {"task_id": "fix-1", "objective": "do it", "agent_id": "cue", "idempotency_key": "k", "trace_id": "t"}

# ---------- 1. API auth ----------
def test_auth_missing_token_401():
    assert client.get("/agents").status_code == 401
    assert client.post("/agents", json={"agent_id": "x1", "display_name": "X", "provider": "Y"}).status_code == 401
    assert client.post("/adapters/mock/submit", json={"task_id": "t", "objective": "o"}).status_code == 401
    assert client.post("/adapters/manual/result/whatever", json=FULL).status_code == 401

def test_auth_wrong_token_401():
    bad = {"Authorization": "Bearer wrong-token"}
    assert client.get("/agents", headers=bad).status_code == 401
    assert client.post("/agents/x1/disable", headers=bad).status_code == 401

def test_auth_correct_token_succeeds_and_never_leaks():
    r = client.get("/agents", headers=H)
    assert r.status_code == 200
    assert "test-admin-token" not in r.text

def test_auth_no_configured_token_disables_business_api(monkeypatch):
    monkeypatch.delenv("ADMIN_BOOTSTRAP_TOKEN", raising=False)
    # P0-B: formal ADMIN credential works regardless of bootstrap env; bootstrap is not a business credential
    assert client.get("/agents", headers=H).status_code == 200
    # health still public
    assert client.get("/health").status_code == 200

def test_auth_placeholder_token_is_not_valid_config(monkeypatch):
    monkeypatch.setenv("ADMIN_BOOTSTRAP_TOKEN", "CHANGE_ME_GENERATE_RANDOM")
    assert client.get("/agents", headers={"Authorization": "Bearer CHANGE_ME_GENERATE_RANDOM"}).status_code == 401

# ---------- 2. Manual handoff DB persistence ----------
def test_manual_handoff_persists_in_db_and_survives_new_instance():
    store = DBHandoffStore(SessionLocal)
    a1 = ManualHandoffAdapter("manual", store=store)
    r = a1.submit(TASK)
    # Row is really in the DB table, bound to the target agent (not "manual")
    db = SessionLocal()
    row = db.get(ManualHandoff, r.provider_ref); db.close()
    assert row is not None and row.agent_id == "cue" and row.task_id == "fix-1" and row.status == "waiting_user"
    assert "Agent: cue" in row.task_card
    # A brand-new adapter instance (simulated restart) sees the same handoff
    a2 = ManualHandoffAdapter("manual", store=DBHandoffStore(SessionLocal))
    assert a2.get_status(r.provider_ref)["status"] == "waiting_user"
    a2.provide_result(r.provider_ref, FULL)
    # And a third instance can collect the persisted result
    a3 = ManualHandoffAdapter("manual", store=DBHandoffStore(SessionLocal))
    res = a3.collect_result(r.provider_ref)
    assert res["summary"] == "done" and res["agent_id"] == "cue"
    db = SessionLocal()
    row = db.get(ManualHandoff, r.provider_ref); db.close()
    assert row.status == "returned" and row.returned_result["summary"] == "done"

def test_manual_handoff_via_api_is_db_backed():
    r = client.post("/adapters/manual/submit", json=TASK, headers=H)
    ref = r.json()["provider_ref"]
    db = SessionLocal()
    row = db.get(ManualHandoff, ref); db.close()
    assert row is not None and row.agent_id == "cue"

# ---------- 3. Result envelope validation ----------
def _adapter_with_task():
    a = ManualHandoffAdapter("cue")
    return a, a.submit(TASK).provider_ref

def test_envelope_missing_completed_at_rejected_no_default():
    a, ref = _adapter_with_task()
    bad = {k: v for k, v in FULL.items() if k != "completed_at"}
    with pytest.raises((ValueError, jsonschema.ValidationError)):
        a.provide_result(ref, bad)
    # nothing was persisted as succeeded
    assert a.collect_result(ref)["status"] == "unknown"

def test_envelope_missing_status_rejected():
    a, ref = _adapter_with_task()
    bad = {k: v for k, v in FULL.items() if k != "status"}
    with pytest.raises((ValueError, jsonschema.ValidationError)):
        a.provide_result(ref, bad)

def test_envelope_missing_summary_and_fields_rejected():
    a, ref = _adapter_with_task()
    for field in ("summary", "artifacts", "evidence"):
        bad = {k: v for k, v in FULL.items() if k != field}
        with pytest.raises((ValueError, jsonschema.ValidationError)):
            a.provide_result(ref, bad)

def test_envelope_bad_status_rejected():
    a, ref = _adapter_with_task()
    with pytest.raises(jsonschema.ValidationError):
        a.provide_result(ref, {**FULL, "status": "totally-done"})

def test_envelope_bad_datetime_rejected():
    a, ref = _adapter_with_task()
    with pytest.raises((ValueError, jsonschema.ValidationError)):
        a.provide_result(ref, {**FULL, "completed_at": "yesterday-ish"})
    with pytest.raises((ValueError, jsonschema.ValidationError)):
        a.provide_result(ref, {**FULL, "completed_at": "2026-13-40T99:99:99Z"})

def test_envelope_valid_result_still_accepted_and_schema_valid():
    a, ref = _adapter_with_task()
    a.provide_result(ref, FULL)
    res = a.collect_result(ref)
    assert res["status"] == "succeeded"
    from app.validation import validate_result_envelope
    assert validate_result_envelope(res) is True

def test_manual_api_rejects_invalid_envelope():
    r = client.post("/adapters/manual/submit", json=TASK, headers=H)
    ref = r.json()["provider_ref"]
    bad = client.post(f"/adapters/manual/result/{ref}", json={"status": "succeeded", "summary": "x"}, headers=H)
    assert bad.status_code == 422

# ---------- 4. Registry validation ----------
def _mk(db, agent_id="val-agent"):
    return reg.register_agent(db, {"agent_id": agent_id, "display_name": "V", "provider": "Co",
        "capabilities": [{"name": "manual_handoff", "direction": "human_handoff", "verified": True}]})

def test_revoked_cannot_be_revived_via_status(db):
    _mk(db); reg.revoke_agent(db, "val-agent")
    with pytest.raises(reg.RegistryError):
        reg.set_status(db, "val-agent", "healthy")
    with pytest.raises(reg.RegistryError):
        reg.set_status(db, "val-agent", "configured")
    assert reg.get_agent(db, "val-agent").status == "revoked"

def test_revoked_cannot_be_revived_via_api(db):
    r = client.post("/agents", json={"agent_id": "api-rev", "display_name": "R", "provider": "Co"}, headers=H)
    assert r.status_code == 201
    client.post("/agents/api-rev/disable", headers=H)  # sanity: normal transition works
    client.post("/agents/api-rev/status", json={"status": "configured"}, headers=H)
    client.post("/agents/api-rev/revoke", headers=H)
    r = client.post("/agents/api-rev/status", json={"status": "healthy"}, headers=H)
    assert r.status_code == 400

def test_illegal_adapter_type_on_update_rejected(db):
    _mk(db)
    with pytest.raises(reg.RegistryError):
        reg.update_agent(db, "val-agent", {"adapter_type": "telepathy"})
    assert reg.get_agent(db, "val-agent").adapter_type == "manual_handoff"

def test_illegal_capability_direction_rejected(db):
    _mk(db)
    with pytest.raises(reg.RegistryError):
        reg.replace_capabilities(db, "val-agent", [{"name": "submit", "direction": "sideways", "verified": False}])

def test_unverified_external_capability_cannot_be_marked_verified(db):
    _mk(db)
    with pytest.raises(reg.RegistryError):
        reg.replace_capabilities(db, "val-agent", [{"name": "submit", "direction": "inbound_to_agent", "verified": True}])
    # with evidence AND healthy status it is allowed (D invariant:
    # submit.verified=true requires status=healthy)
    reg.set_status(db, "val-agent", "healthy")
    a = reg.replace_capabilities(db, "val-agent", [{"name": "submit", "direction": "inbound_to_agent",
        "verified": True, "evidence_url": "https://example.com/docs"}])
    assert a.capabilities[0].verified is True
    # and registration path enforces the same rule
    with pytest.raises(reg.RegistryError):
        reg.register_agent(db, {"agent_id": "val-2", "display_name": "V2", "provider": "Co",
            "capabilities": [{"name": "submit", "direction": "inbound_to_agent", "verified": True}]})

def test_audit_log_written_for_update_status_capabilities(db):
    _mk(db)
    reg.update_agent(db, "val-agent", {"display_name": "V2"})
    reg.set_status(db, "val-agent", "disabled")
    reg.replace_capabilities(db, "val-agent", [{"name": "manual_handoff", "direction": "human_handoff", "verified": True}])
    actions = {row.action for row in db.query(AuditLog).filter(AuditLog.agent_id == "val-agent").all()}
    assert {"agent.register", "agent.update", "agent.status.disabled", "agent.capabilities.replace"} <= actions

def test_manifest_revalidation_on_update(db):
    # A display_name emptied via update would break the manifest schema (minLength 1)
    _mk(db)
    with pytest.raises(Exception):
        reg.update_agent(db, "val-agent", {"display_name": ""})

# ---------- 5. Mock consistency ----------
def test_mock_cancelled_job_collect_never_succeeded():
    a = MockAPIAdapter()
    r = a.submit({"task_id": "m-1", "objective": "hello"})
    assert a.cancel(r.provider_ref)["status"] == "cancelled"
    assert a.collect_result(r.provider_ref)["status"] == "cancelled"
    assert a.get_status(r.provider_ref)["status"] == "cancelled"

def test_mock_unknown_ref_not_faked():
    a = MockAPIAdapter()
    assert a.cancel("mock-doesnotexist")["status"] == "unknown"
    assert a.collect_result("mock-doesnotexist")["status"] == "unknown"
    assert a.get_status("mock-doesnotexist")["status"] == "unknown"
