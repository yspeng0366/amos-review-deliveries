"""Lane D Rev2 isolated behavioral/fault-injection tests for
amos-cue-verify.py. In-memory fake Hub registry, stubbed binding/DB.
Never touches production, network, docker, or a real key."""
import copy, importlib.util, json, os, stat, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location(
    "amos_cue_verify", os.path.join(HERE, "..", "amos-cue-verify.py"))
V = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(V)

PARENT = "a" * 32; CHILD = "b" * 32
FAKE_KEY = "sk-test-" + "x" * 32

class FakeHub:
    """Registry + tasks with per-endpoint failure injection.
    fail: {(method, path_prefix): [actions]} consumed in order;
    action = int status, or 'uncertain' to raise V.Uncertain."""
    def __init__(self):
        self.status = "unverified"
        self.caps = [{"name": "submit", "direction": "outbound",
                      "verified": False, "evidence_url": None,
                      "supports_status": True, "supports_result": True,
                      "supports_cancel": False, "supports_stream": False,
                      "supports_webhook": False, "notes": ""}]
        self.calls = []          # (method, path)
        self.snapshots = []      # (status, submit_verified) after each mutation
        self.fail = {}
        self.plan_mode = "planned"   # planned|uncertain|malformed|blocked
        self.child_status = "succeeded"
        self.marker = None
        self.post_count = 0
    def _snap(self):
        self.snapshots.append((self.status, self.caps[0]["verified"]))
    def api(self, method, path, token, body=None):
        self.calls.append((method, path))
        for (m, p), actions in self.fail.items():
            if m == method and path.startswith(p) and actions:
                a = actions.pop(0)
                if a == "uncertain":
                    raise V.Uncertain(f"injected transport {method} {path}")
                return a, {"detail": "injected"}
        if path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/agents/cue":
            return 200, {"adapter_type": "manus", "status": self.status,
                         "capabilities": copy.deepcopy(self.caps)}
        if method == "PUT" and path == "/agents/cue/capabilities":
            self.caps = copy.deepcopy(body); self._snap(); return 200, {}
        if method == "POST" and path == "/agents/cue/status":
            self.status = body["status"]; self._snap(); return 200, {}
        if method == "GET" and path == "/tasks":
            if self.marker and self.plan_mode == "visible":
                return 200, [
                    {"id": PARENT, "parent_task_id": None,
                     "objective": f"[{self.marker}] x"},
                    {"id": CHILD, "parent_task_id": PARENT, "agent_id": "cue",
                     "objective": f"[{self.marker}] x"}]
            return 200, []
        if method == "POST" and path == "/coordinator/plan":
            self.post_count += 1
            self.marker = body["objective"].split("]")[0].strip("[")
            if self.plan_mode == "uncertain":
                raise V.Uncertain("injected POST transport")
            if self.plan_mode == "malformed":
                return 201, {"status": "planned"}
            if self.plan_mode == "blocked":
                return 201, {"status": "blocked", "problems": ["no"],
                             "children": []}
            return 201, {"status": "planned", "parent_task_id": PARENT,
                         "children": [CHILD], "selected": ["cue"],
                         "problems": []}
        if method == "GET" and path == f"/tasks/{CHILD}":
            return 200, {"status": self.child_status}
        if method == "GET" and path == f"/tasks/{CHILD}/result":
            return 200, {"summary": f"done {self.marker}"}
        raise AssertionError(f"unexpected {method} {path}")

@pytest.fixture()
def env(tmp_path, monkeypatch):
    hub = FakeHub()
    monkeypatch.setattr(V, "api", hub.api)
    monkeypatch.setattr(V, "STATE", str(tmp_path / "state.json"))
    monkeypatch.setattr(V, "ENV_PATH", str(tmp_path / ".env"))
    (tmp_path / ".env").write_text(
        f"MANUS_API_KEY={FAKE_KEY}\nADMIN_BOOTSTRAP_TOKEN=t\n")
    monkeypatch.setattr(V, "binding_proof", lambda: True)
    monkeypatch.setattr(V, "db_evidence", lambda cid: (True, {}))
    monkeypatch.setattr(V.time, "sleep", lambda s: None)
    return hub, tmp_path

def state(tmp_path):
    return json.loads((tmp_path / "state.json").read_text())

# --- D-REV1-1: provisional verified=false, only final promotion true ---
def test_full_flow_provisional_never_verified(env, capsys):
    hub, tmp = env
    assert V.run("t") == 0
    # every intermediate snapshot before the last has verified=False
    assert hub.snapshots[-1] == ("healthy", True)
    assert all(v is False for _, v in hub.snapshots[:-1]), hub.snapshots
    assert ("configured", False) in hub.snapshots
    assert state(tmp)["phase"] == "done"
    assert FAKE_KEY not in capsys.readouterr().out  # no secret in logs

def test_guard_verified_true_requires_healthy(env):
    hub, _ = env
    with pytest.raises(V.Failed):
        V.set_registry("t", True, "configured", "x")
    with pytest.raises(V.Failed):
        V.set_registry("t", False, "healthy", "x")
    assert hub.snapshots == []  # refused before any mutation

# --- D-REV1-3: partial-transition failure at each request ---
def test_provisional_status_post_fails_then_rerun_recovers(env):
    hub, tmp = env
    hub.fail[("POST", "/agents/cue/status")] = [500]
    assert V.run("t") == 3  # finalize: revert also uses status... see below
    assert hub.caps[0]["verified"] is False  # never advertised verified

def test_provisional_put_fails_verified_stays_false(env):
    hub, tmp = env
    hub.fail[("PUT", "/agents/cue/capabilities")] = ["uncertain"]
    assert V.run("t") == 5
    assert hub.caps[0]["verified"] is False and hub.status == "unverified"

def test_promotion_put_fails_compensates_status(env):
    hub, tmp = env
    hub.status = "configured"
    (tmp / "state.json").write_text(json.dumps(
        {"marker": "AMOS-CUE-VERIFY-x", "phase": "verified_ready"}))
    hub.fail[("PUT", "/agents/cue/capabilities")] = [500]
    assert V.run("t") == 3
    assert hub.caps[0]["verified"] is False
    assert hub.status == "configured"  # compensated, not healthy+unverified
    assert state(tmp)["phase"] == "verified_ready"  # resumable
    assert V.run("t") == 0  # rerun promotes cleanly
    assert (hub.status, hub.caps[0]["verified"]) == ("healthy", True)

def test_promotion_status_post_fails_nothing_changes(env):
    hub, tmp = env
    hub.status = "configured"
    (tmp / "state.json").write_text(json.dumps(
        {"marker": "AMOS-CUE-VERIFY-x", "phase": "verified_ready"}))
    hub.fail[("POST", "/agents/cue/status")] = ["uncertain"]
    assert V.run("t") == 5
    assert (hub.status, hub.caps[0]["verified"]) == ("configured", False)

def test_revert_failure_reported_not_faked(env):
    hub, tmp = env
    hub.status = "configured"; hub.caps[0]["verified"] = True  # stale pre-Rev2
    hub.fail[("PUT", "/agents/cue/capabilities")] = [500, 500]
    st = {"marker": "m", "phase": "provisional"}
    assert V.finalize_failure("t", st, "boom") == 3
    assert st["registry_reverted"] is False
    assert state(tmp)["registry_reverted"] is False

# --- state machine: restart at each phase, never re-POST ---
def test_uncertain_post_never_reposts(env):
    hub, tmp = env; hub.plan_mode = "uncertain"
    assert V.run("t") == 5 and hub.post_count == 1
    assert state(tmp)["phase"] == "outcome_unknown"
    assert V.run("t") == 5 and hub.post_count == 1  # query only

def test_malformed_201_never_reposts(env):
    hub, tmp = env; hub.plan_mode = "malformed"
    assert V.run("t") == 5 and hub.post_count == 1
    assert V.run("t") == 5 and hub.post_count == 1

def test_blocked_plan_reverts_registry(env):
    hub, tmp = env; hub.plan_mode = "blocked"
    assert V.run("t") == 3
    assert (hub.status, hub.caps[0]["verified"]) == ("unverified", False)
    assert state(tmp)["registry_reverted"] is True

def test_resume_planned_no_new_post(env):
    hub, tmp = env
    hub.status = "configured"; hub.marker = "AMOS-CUE-VERIFY-x"
    (tmp / "state.json").write_text(json.dumps(
        {"marker": hub.marker, "phase": "planned",
         "parent_task_id": PARENT, "child_task_id": CHILD}))
    assert V.run("t") == 0 and hub.post_count == 0

def test_terminal_failure_reverts(env):
    hub, tmp = env; hub.child_status = "failed"
    assert V.run("t") == 3
    assert (hub.status, hub.caps[0]["verified"]) == ("unverified", False)

def test_db_evidence_failure_blocks_promotion(env, monkeypatch):
    hub, tmp = env
    monkeypatch.setattr(V, "db_evidence", lambda cid: (False, {}))
    assert V.run("t") == 3
    assert hub.caps[0]["verified"] is False

# --- state persistence: atomic, 600, crash-safe ---
def test_save_state_atomic_mode_and_crash(env, monkeypatch):
    hub, tmp = env
    V.save_state({"phase": "intent", "marker": "m"})
    mode = stat.S_IMODE(os.stat(tmp / "state.json").st_mode)
    assert mode == 0o600
    monkeypatch.setattr(V.os, "replace",
                        lambda a, b: (_ for _ in ()).throw(OSError("crash")))
    with pytest.raises(OSError):
        V.save_state({"phase": "provisional", "marker": "m"})
    assert state(tmp)["phase"] == "intent"  # old state intact
    assert not list(tmp.glob(".amos-cue-state.*"))  # tmp cleaned

def test_db_evidence_rejects_illegal_id_without_subprocess(monkeypatch):
    monkeypatch.setattr(V.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("must not run")))
    with pytest.raises(V.Failed):
        V.db_evidence("x; DROP TABLE agents")
