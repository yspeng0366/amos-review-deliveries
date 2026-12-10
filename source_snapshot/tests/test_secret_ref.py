"""secret_ref must be a credential REFERENCE, never a credential value.

Covers: unified validator unit tests, Registry service layer (create +
update, no DB write on failure, no leak into audit), API layer (create +
update, no leak into responses).
"""
import pytest
from fastapi.testclient import TestClient
from app.api import app
from app import registry as reg
from app.models import AuditLog
from app.secret_ref import validate_secret_ref, is_valid_secret_ref

client = TestClient(app)
H = {"Authorization": "Bearer test-admin-token-not-a-real-secret"}
FAKE = "sk-live-example-not-a-real-key"

# ---------- unit: the unified validator ----------
@pytest.mark.parametrize("good", ["env:CUE_API_KEY", "env:_PRIVATE_1", "env:A",
                                  "vault://amos/agents/cue/api-key", "vault://kv/secret-1", None])
def test_validator_accepts_references(good):
    assert validate_secret_ref(good) == good
    assert is_valid_secret_ref(good) is True

@pytest.mark.parametrize("bad", [FAKE, "password123", "Bearer abcdefghij", "api_key=xyz123",
                                 "vault:missing-slashes", "vault://", "env:", "env:lowercase",
                                 "env:HAS SPACE", "vault://has space/x", "", "ghp_1234567890abcdef",
                                 "postgres://user:pass@host/db"])
def test_validator_rejects_plaintext(bad):
    assert is_valid_secret_ref(bad) is False
    with pytest.raises(ValueError) as ei:
        validate_secret_ref(bad)
    # Error must not echo the submitted value. Exempt "env:"/"vault://"
    # themselves: those two strings are the format syntax named in the
    # generic error message, not leaked input.
    if bad and bad not in ("env:", "vault://"):
        assert bad not in str(ei.value)

# ---------- Registry service layer ----------
def test_registry_create_rejects_plaintext_and_writes_nothing(db):
    with pytest.raises(reg.RegistryError) as ei:
        reg.register_agent(db, {"agent_id": "sr-1", "display_name": "S", "provider": "Co", "secret_ref": FAKE})
    assert FAKE not in str(ei.value)
    assert reg.get_agent(db, "sr-1") is None
    # nothing about the value in the audit log either
    assert all(FAKE not in str(r.detail) for r in db.query(AuditLog).all())

def test_registry_create_accepts_env_and_vault_refs(db):
    a = reg.register_agent(db, {"agent_id": "sr-2", "display_name": "S", "provider": "Co", "secret_ref": "env:CUE_API_KEY"})
    assert a.secret_ref == "env:CUE_API_KEY"
    b = reg.register_agent(db, {"agent_id": "sr-3", "display_name": "S", "provider": "Co", "secret_ref": "vault://amos/agents/hark/token"})
    assert b.secret_ref == "vault://amos/agents/hark/token"
    c = reg.register_agent(db, {"agent_id": "sr-4", "display_name": "S", "provider": "Co", "secret_ref": None})
    assert c.secret_ref is None

def test_registry_update_rejects_plaintext_and_keeps_old_value(db):
    reg.register_agent(db, {"agent_id": "sr-5", "display_name": "S", "provider": "Co", "secret_ref": "env:OLD_KEY"})
    with pytest.raises(reg.RegistryError):
        reg.update_agent(db, "sr-5", {"secret_ref": FAKE})
    db.expire_all()
    assert reg.get_agent(db, "sr-5").secret_ref == "env:OLD_KEY"

def test_registry_update_accepts_references(db):
    reg.register_agent(db, {"agent_id": "sr-6", "display_name": "S", "provider": "Co"})
    a = reg.update_agent(db, "sr-6", {"secret_ref": "vault://amos/agents/sr6/key"})
    assert a.secret_ref == "vault://amos/agents/sr6/key"
    a = reg.update_agent(db, "sr-6", {"secret_ref": "env:NEW_KEY_2"})
    assert a.secret_ref == "env:NEW_KEY_2"

# ---------- API layer ----------
def test_api_create_rejects_plaintext_no_leak_no_record():
    r = client.post("/agents", json={"agent_id": "sr-api-1", "display_name": "S", "provider": "Co", "secret_ref": FAKE}, headers=H)
    assert r.status_code in (400, 422)
    assert FAKE not in r.text  # response must not echo the credential
    assert client.get("/agents/sr-api-1", headers=H).status_code == 404

def test_api_create_accepts_references():
    r = client.post("/agents", json={"agent_id": "sr-api-2", "display_name": "S", "provider": "Co", "secret_ref": "env:MY_SERVICE_TOKEN"}, headers=H)
    assert r.status_code == 201 and r.json()["auth"]["secret_ref"] == "env:MY_SERVICE_TOKEN"
    r = client.post("/agents", json={"agent_id": "sr-api-3", "display_name": "S", "provider": "Co", "secret_ref": "vault://amos/agents/x/key"}, headers=H)
    assert r.status_code == 201 and r.json()["auth"]["secret_ref"] == "vault://amos/agents/x/key"

def test_api_update_rejects_plaintext_no_leak_keeps_old():
    client.post("/agents", json={"agent_id": "sr-api-4", "display_name": "S", "provider": "Co", "secret_ref": "env:KEEP_ME"}, headers=H)
    r = client.patch("/agents/sr-api-4", json={"secret_ref": FAKE}, headers=H)
    assert r.status_code in (400, 422)
    assert FAKE not in r.text
    assert client.get("/agents/sr-api-4", headers=H).json()["auth"]["secret_ref"] == "env:KEEP_ME"

def test_api_update_accepts_vault_reference():
    client.post("/agents", json={"agent_id": "sr-api-5", "display_name": "S", "provider": "Co"}, headers=H)
    r = client.patch("/agents/sr-api-5", json={"secret_ref": "vault://amos/agents/sr-api-5/key"}, headers=H)
    assert r.status_code == 200 and r.json()["auth"]["secret_ref"] == "vault://amos/agents/sr-api-5/key"

def test_original_reproduction_is_fixed():
    # The exact reproduction from the round-3 review:
    r = client.post("/agents", json={"agent_id": "repro-1", "display_name": "R", "provider": "Co",
                                     "secret_ref": "sk-live-example-not-a-real-key"}, headers=H)
    assert r.status_code != 201
    assert "sk-live-example-not-a-real-key" not in r.text
    assert client.get("/agents/repro-1", headers=H).status_code == 404
