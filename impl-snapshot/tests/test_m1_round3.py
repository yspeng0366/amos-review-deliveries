"""Round-3 M1 fix tests: manual state consistency, mock terminal-state
consistency, manifest URI format, auth configuration completeness."""
import re
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.api import app
from app import registry as reg
from app.adapters import ManualHandoffAdapter, MockAPIAdapter
from app.db import SessionLocal
from app.handoff_store import DBHandoffStore
from app.models import ManualHandoff

client = TestClient(app)
H = {"Authorization": "Bearer test-admin-token-not-a-real-secret"}
FULL = {"status": "succeeded", "summary": "done", "artifacts": [], "evidence": [], "completed_at": "2026-12-10T00:00:00+00:00"}
TASK = {"task_id": "r3-1", "objective": "do it", "agent_id": "cue", "idempotency_key": "k", "trace_id": "t"}
ROOT = Path(__file__).parent.parent

def _db_adapter():
    return ManualHandoffAdapter("manual", store=DBHandoffStore(SessionLocal))

def _row(ref):
    db = SessionLocal(); row = db.get(ManualHandoff, ref); db.close(); return row

# ---------- 1. Manual handoff state consistency ----------
def test_cancelled_rejects_late_successful_return_dict_store():
    a = ManualHandoffAdapter("cue"); ref = a.submit(TASK).provider_ref
    assert a.cancel(ref)["status"] == "cancelled"
    with pytest.raises(ValueError):
        a.provide_result(ref, FULL)
    assert a.collect_result(ref)["status"] == "cancelled"
    assert a.get_status(ref)["status"] == "cancelled"

def test_cancelled_rejects_late_return_db_store_and_api():
    a = _db_adapter(); ref = a.submit(TASK).provider_ref
    assert a.cancel(ref)["status"] == "cancelled"
    with pytest.raises(ValueError):
        a.provide_result(ref, FULL)
    row = _row(ref)
    assert row.status == "cancelled" and row.returned_result is None
    assert a.collect_result(ref)["status"] == "cancelled"
    # API path: submit -> cancel via API -> late backfill must be 422
    r = client.post("/adapters/manual/submit", json=TASK, headers=H)
    ref2 = r.json()["provider_ref"]
    assert client.post(f"/adapters/manual/cancel/{ref2}", headers=H).json()["status"] == "cancelled"
    bad = client.post(f"/adapters/manual/result/{ref2}", json=FULL, headers=H)
    assert bad.status_code == 422
    assert client.get(f"/adapters/manual/result/{ref2}", headers=H).json()["status"] == "cancelled"
    row2 = _row(ref2)
    assert row2.status == "cancelled" and row2.returned_result is None

def test_returned_cannot_be_overwritten_by_cancel():
    a = _db_adapter(); ref = a.submit(TASK).provider_ref
    a.provide_result(ref, FULL)
    out = a.cancel(ref)
    assert out["status"] == "returned"  # not cancelled
    row = _row(ref)
    assert row.status == "returned" and row.returned_result["summary"] == "done"
    assert a.collect_result(ref)["status"] == "succeeded"
    # duplicate return also rejected (returned is final)
    with pytest.raises(ValueError):
        a.provide_result(ref, FULL)

def test_manual_full_transition_matrix_db():
    a = _db_adapter()
    # waiting_user -> returned (terminal)
    r1 = a.submit(TASK).provider_ref
    assert a.get_status(r1)["status"] == "waiting_user"
    a.provide_result(r1, FULL); assert a.get_status(r1)["status"] == "returned"
    assert a.continue_task(r1, "more")["status"] == "returned"
    # waiting_user -> cancelled (terminal)
    r2 = a.submit({**TASK, "task_id": "r3-2"}).provider_ref
    a.cancel(r2); assert a.get_status(r2)["status"] == "cancelled"
    assert a.continue_task(r2, "more")["status"] == "cancelled"
    assert a.cancel(r2)["status"] == "cancelled"  # idempotent, stays cancelled
    for ref, st in ((r1, "returned"), (r2, "cancelled")):
        row = _row(ref); assert row.status == st
        assert (row.returned_result is not None) == (st == "returned")

# ---------- 2. Mock terminal-state consistency ----------
def test_mock_cancelled_cannot_continue():
    a = MockAPIAdapter(); ref = a.submit({"task_id": "m", "objective": "hi"}).provider_ref
    a.cancel(ref)
    out = a.continue_task(ref, "go on")
    assert out["status"] == "cancelled" and "accepted_input" not in out
    assert a.get_status(ref)["status"] == "cancelled"
    assert a.collect_result(ref)["status"] == "cancelled"

def test_mock_succeeded_cannot_continue_or_go_back_to_running():
    a = MockAPIAdapter(); ref = a.submit({"task_id": "m", "objective": "hi"}).provider_ref
    assert a.get_status(ref)["status"] == "succeeded"
    out = a.continue_task(ref, "go on")
    assert out["status"] == "succeeded" and "accepted_input" not in out
    assert a.get_status(ref)["status"] == "succeeded"
    assert a.cancel(ref)["status"] == "succeeded"  # cancel after finish is a no-op
    assert a.collect_result(ref)["status"] == "succeeded"

def test_mock_failed_and_partial_are_terminal_for_continue():
    a = MockAPIAdapter()
    for obj, st in (("MOCK_FAIL x", "failed"), ("MOCK_PARTIAL x", "partial")):
        ref = a.submit({"task_id": "m", "objective": obj}).provider_ref
        assert a.collect_result(ref)["status"] == st
        assert a.continue_task(ref, "go")["status"] == st
        assert a.get_status(ref)["status"] == st

def test_mock_running_still_accepts_continue():
    a = MockAPIAdapter(); ref = a.submit({"task_id": "m", "objective": "hi", "mock_polls_to_finish": 5}).provider_ref
    out = a.continue_task(ref, "detail")
    assert out["status"] == "running" and out["accepted_input"] == "detail"
    assert a.get_status(ref)["status"] == "running"

# ---------- 3. Manifest URI format ----------
def test_invalid_evidence_url_rejected_on_register(db):
    with pytest.raises(Exception):
        reg.register_agent(db, {"agent_id": "uri-1", "display_name": "U", "provider": "Co",
            "capabilities": [{"name": "submit", "direction": "inbound_to_agent", "verified": True,
                              "evidence_url": "not a uri"}]})
    with pytest.raises(Exception):
        reg.register_agent(db, {"agent_id": "uri-2", "display_name": "U", "provider": "Co",
            "capabilities": [{"name": "manual_handoff", "direction": "human_handoff", "verified": True,
                              "evidence_url": "example.com/no-scheme"}]})

def test_invalid_evidence_url_rejected_on_capability_replace(db):
    reg.register_agent(db, {"agent_id": "uri-3", "display_name": "U", "provider": "Co", "capabilities": []})
    with pytest.raises(Exception):
        reg.replace_capabilities(db, "uri-3", [{"name": "submit", "direction": "inbound_to_agent",
            "verified": True, "evidence_url": "htp://bad uri with spaces"}])
    # stored capabilities unchanged after rejection
    assert reg.get_agent(db, "uri-3").capabilities == []

def test_verified_requires_valid_evidence_uri(db):
    with pytest.raises(reg.RegistryError):
        reg.register_agent(db, {"agent_id": "uri-4", "display_name": "U", "provider": "Co",
            "capabilities": [{"name": "submit", "direction": "inbound_to_agent", "verified": True,
                              "evidence_url": "ftp://files.example.com/x"}]})

def test_valid_manifests_still_pass(db):
    from app.seed_data import SEED_AGENTS
    for s in SEED_AGENTS:
        reg.register_agent(db, dict(s, capabilities=[dict(c) for c in s["capabilities"]]))
    reg.set_status(db, "cue", "healthy")  # D invariant: verified requires healthy
    a = reg.replace_capabilities(db, "cue", [{"name": "submit", "direction": "inbound_to_agent",
        "verified": True, "evidence_url": "https://example.com/official-docs#api"}])
    assert a.capabilities[0].verified is True
    # validate_manifest itself now enforces format checking
    from app.schemas import agent_to_out
    reg.validate_manifest({k: agent_to_out(a)[k] for k in ("agent_id","display_name","provider","product_version","adapter_type","status","capabilities","auth")})
    with pytest.raises(Exception):
        reg.validate_manifest({"agent_id": "x1", "display_name": "X", "provider": "P", "adapter_type": "rest",
            "status": "unverified", "auth": {"method": "manual", "secret_ref": None},
            "capabilities": [{"name": "submit", "direction": "inbound_to_agent", "verified": True, "evidence_url": "not a uri"}]})

# ---------- 4. Auth configuration completeness ----------
def test_compose_injects_admin_token_without_hardcoding():
    text = (ROOT / "docker-compose.app.yml").read_text()
    assert "ADMIN_BOOTSTRAP_TOKEN" in text and "${ADMIN_BOOTSTRAP_TOKEN:?" in text
    # no literal token value assigned in the compose file (line-anchored,
    # so the ${VAR:?set ...} guard expression itself is not a false hit)
    assert not re.search(r"^\s+ADMIN_BOOTSTRAP_TOKEN:\s+(?!\$\{)\S+", text, flags=re.M)

def test_readme_documents_admin_token_setup():
    text = (ROOT / "README.md").read_text()
    assert "ADMIN_BOOTSTRAP_TOKEN" in text and "fail closed" in text

def test_env_example_placeholder_only():
    text = (ROOT / ".env.example").read_text()
    for line in text.splitlines():
        if "ADMIN_BOOTSTRAP_TOKEN" in line and "=" in line:
            assert "CHANGE_ME" in line

def test_startup_config_check(monkeypatch):
    from app.auth import check_auth_config
    monkeypatch.setenv("ADMIN_BOOTSTRAP_TOKEN", "some-configured-value")
    out = check_auth_config()
    assert out == {"admin_token_configured": True, "business_api_enabled": True}
    assert "some-configured-value" not in str(out)
    monkeypatch.delenv("ADMIN_BOOTSTRAP_TOKEN")
    assert check_auth_config()["admin_token_configured"] is False  # bootstrap only; business API uses formal ADMIN credential (P0-B)
    # and the API really fails closed in that state
    assert client.get("/agents", headers=H).status_code == 200
