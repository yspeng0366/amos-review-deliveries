"""M2-1D-E — credential injection security tests.

No real Manus credential is used anywhere in this file: every value
is an obvious test fake. The tests pin the injection contract:
missing variable -> clear config error; placeholder -> NOT a
credential; present -> resolved from the process environment only;
errors and API responses never contain the value; API and Worker
resolve identically; .env is git-ignored; illegal secret_ref input
stays fail-closed.
"""
import os
import subprocess
import httpx
import pytest
from app import registry as reg
from app.adapters.manus_cue import ManusConfigError, ManusCueAdapter
from app.secret_ref import is_valid_secret_ref, validate_secret_ref
from app.seed_data import SEED_AGENTS
from app.tasks import TaskService

FAKE = "fake-test-credential-not-real-1234"
VAR = "MANUS_M21DE_TEST_KEY"

def _adapter():
    return ManusCueAdapter(
        agent_id="cue",
        config={"agent_task_id": "agent-task-x", "secret_ref": f"env:{VAR}"},
        transport=httpx.MockTransport(lambda req: httpx.Response(
            200, json={"ok": True, "user": {"id": "u1"}})),
    )

def test_missing_env_var_is_a_clear_config_error(monkeypatch):
    monkeypatch.delenv(VAR, raising=False)
    a = _adapter()
    health = a.health_check()
    assert health.status == "unknown"
    assert FAKE not in health.detail
    with pytest.raises(ManusConfigError):
        a.authorize()

@pytest.mark.parametrize("placeholder", [
    "CHANGE_ME", "changeme", "change-me", "placeholder",
    "your-api-key", "your-manus-key-here", "xxxxxxxx", "****",
    "replace-me", "MANUS_API_KEY",
])
def test_placeholder_value_is_not_a_credential(monkeypatch, placeholder):
    monkeypatch.setenv(VAR, placeholder)
    a = _adapter()
    with pytest.raises(ManusConfigError) as ei:
        a.authorize()
    if placeholder != "placeholder":  # that word is message vocabulary, not an echo
        assert placeholder not in str(ei.value)
    assert a.health_check().status == "unknown"

def test_present_fake_value_resolves_and_authenticates(monkeypatch):
    seen = {}

    def handler(req):
        seen["header"] = req.headers.get("x-manus-api-key")
        return httpx.Response(200, json={"ok": True, "user": {"id": "u1"}})

    monkeypatch.setenv(VAR, FAKE)
    a = ManusCueAdapter(
        agent_id="cue",
        config={"agent_task_id": "agent-task-x", "secret_ref": f"env:{VAR}"},
        transport=httpx.MockTransport(handler))
    out = a.authorize()
    assert seen["header"] == FAKE  # the test's own fake reached the header
    assert FAKE not in str(out)     # ...and nothing echoes it back

def test_auth_error_never_contains_the_credential(monkeypatch):
    monkeypatch.setenv(VAR, FAKE)
    a = ManusCueAdapter(
        agent_id="cue",
        config={"agent_task_id": "agent-task-x", "secret_ref": f"env:{VAR}"},
        transport=httpx.MockTransport(lambda req: httpx.Response(
            401, json={"ok": False, "error": {"code": "unauthorized", "message": "bad key"}})))
    health = a.health_check()
    assert health.status == "unhealthy"
    assert FAKE not in health.detail
    with pytest.raises(Exception) as ei:
        a.authorize()
    assert FAKE not in str(ei.value)

def test_api_and_worker_adapters_resolve_identically(db, monkeypatch):
    # API and Worker are separate processes in production, but both
    # build adapters through TaskService from the same registry row
    # and the same process-environment contract.
    monkeypatch.delenv("MANUS_API_KEY", raising=False)
    for a in SEED_AGENTS:
        reg.register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
    db.commit()
    api_side = TaskService(db).adapter_for("cue")
    worker_side = TaskService(db).adapter_for("cue")
    assert api_side.config["secret_ref"] == worker_side.config["secret_ref"] == "env:MANUS_API_KEY"
    for adapter in (api_side, worker_side):
        assert adapter.health_check().status == "unknown"  # same missing-var behaviour

def test_registry_api_response_never_contains_env_value(db, monkeypatch):
    monkeypatch.setenv("MANUS_API_KEY", FAKE)
    for a in SEED_AGENTS:
        reg.register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
    db.commit()
    from fastapi.testclient import TestClient
    from app.api import app
    client = TestClient(app)
    r = client.get("/agents/cue", headers={
        "Authorization": f"Bearer {os.environ['ADMIN_BOOTSTRAP_TOKEN']}"})
    assert r.status_code == 200
    assert "env:MANUS_API_KEY" in r.text       # the reference is visible
    assert FAKE not in r.text                  # the value never is

def test_dotenv_is_git_ignored():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    lines = [ln.strip() for ln in open(os.path.join(root, ".gitignore"))]
    assert ".env" in lines
    if os.path.isdir(os.path.join(root, ".git")):
        rc = subprocess.run(["git", "check-ignore", ".env"], cwd=root,
                            capture_output=True).returncode
        assert rc == 0

def test_compose_passes_the_same_variable_to_api_and_worker():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    text = open(os.path.join(root, "docker-compose.yml")).read()
    assert text.count("MANUS_API_KEY: ${MANUS_API_KEY:-}") == 2  # api + worker

@pytest.mark.parametrize("bad", [
    "sk-live-credential-value", "plainstring", "env:lowercase",
    "env:", "vault://", "vault://has space", "file:///etc/passwd",
    "MANUS_API_KEY",
])
def test_illegal_secret_ref_fails_closed(bad):
    assert is_valid_secret_ref(bad) is False
    with pytest.raises(ValueError) as ei:
        validate_secret_ref(bad)
    if bad not in ("env:", "vault://"):  # those two are message vocabulary
        assert bad not in str(ei.value)  # rejection never echoes the input

def test_env_example_contains_no_real_credential_shape():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for ln in open(os.path.join(root, ".env.example")):
        if ln.startswith("MANUS_API_KEY="):
            value = ln.strip().split("=", 1)[1]
            assert value in ("", "CHANGE_ME") or "CHANGE" in value or "example" in value.lower()
            return
    raise AssertionError("MANUS_API_KEY line missing from .env.example")
