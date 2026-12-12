"""Manus / Cue REST Adapter tests (M2-1D-B).

ALL HTTP goes through httpx.MockTransport — no real Manus API call is
possible from this file: the adapter is constructed with the fake
transport and a fake key in a test-only environment variable.
"""
import json
from pathlib import Path
import httpx, jsonschema, pytest
from app.adapters import ManusCueAdapter
from app.adapters.base import UnsupportedCapability
from app.adapters.manus_cue import (ManusAPIError, ManusAuthError, ManusConfigError,
                                    ManusRateLimitError, ManusTransportError)

KEY = "TEST-KEY-MARKER-9f8e7d6c"
BOUND = "agent-task-001"
FUTURE = 4102444800000  # ms epoch, safely after any submit marker

class FakeManus:
    """Stateful fake of the Manus API v2 surface the adapter uses."""
    def __init__(self):
        self.calls = []            # (method, path)
        self.task_status = "running"
        self.events = []           # newest first
        self.agents = [
            {"id": BOUND, "task_id": BOUND, "nickname": "Default Cue", "email": "a@bot.cue.im",
             "about": "FULL PERSONA TEXT SHOULD NEVER LEAK"},
            {"id": "agent-task-002", "task_id": "agent-task-002", "nickname": "Other", "email": "b@bot.cue.im",
             "about": "persona two"},
        ]
        self.artifacts = []
        self.fail = {}             # endpoint -> ("status", code) | ("timeout",) | ("badjson",)
        self.msg_pages = None      # optional list of (messages, next_cursor) for pagination tests
        self.send_status = "delivered"  # business status returned by task.sendMessage

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        endpoint = path.rsplit("/", 1)[-1]
        mode = self.fail.get(endpoint)
        if mode:
            if mode[0] == "timeout":
                raise httpx.ReadTimeout("simulated timeout", request=request)
            if mode[0] == "badjson":
                return httpx.Response(200, content=b"<html>not json</html>", request=request)
            code = mode[1]
            return httpx.Response(code, json={"ok": False, "error": {"code": f"e{code}", "message": "simulated"}},
                                  request=request)
        if endpoint == "user.me":
            return httpx.Response(200, json={"ok": True, "email": "user@example.com", "name": "Test User"})
        if endpoint == "usage.availableCredits":
            return httpx.Response(200, json={"ok": True, "total_credits": 1300})
        if endpoint == "agent.list":
            return httpx.Response(200, json={"ok": True, "data": self.agents})
        if endpoint == "task.sendMessage":
            return httpx.Response(200, json={"ok": True, "status": self.send_status, "request_id": "req-1"})
        if endpoint == "task.detail":
            return httpx.Response(200, json={"ok": True, "task": {"id": BOUND, "status": self.task_status,
                                                                  "title": "Cue Agent"}})
        if endpoint == "task.listMessages":
            if self.msg_pages is not None:
                cursor = request.url.params.get("cursor")
                idx = 0 if cursor is None else int(cursor)
                msgs, nxt = self.msg_pages[idx]
                body = {"ok": True, "messages": msgs}
                if nxt is not None:
                    body["next_cursor"] = nxt
                return httpx.Response(200, json=body)
            return httpx.Response(200, json={"ok": True, "messages": self.events})
        if endpoint == "artifact.list":
            return httpx.Response(200, json={"ok": True, "artifacts": self.artifacts})
        if endpoint == "task.stop":
            return httpx.Response(200, json={"ok": True, "status": "stopped"})
        if endpoint == "task.confirmAction":
            self.task_status = "running"  # a confirmed task resumes; adapter re-reads this
            return httpx.Response(200, json={"ok": True, "status": "confirmed"})
        return httpx.Response(404, json={"ok": False, "error": {"code": "not_found", "message": "nope"}})

    def posts_to(self, endpoint):
        return [c for c in self.calls if c[0] == "POST" and c[1].endswith(endpoint)]

@pytest.fixture()
def fake():
    return FakeManus()

@pytest.fixture()
def adapter(fake, monkeypatch):
    monkeypatch.setenv("MANUS_TEST_KEY", KEY)
    return ManusCueAdapter("cue", config={"secret_ref": "env:MANUS_TEST_KEY", "agent_task_id": BOUND},
                           transport=httpx.MockTransport(fake.handler))

def ev(type_, ts, **kw):
    d = {"type": type_, "timestamp": str(ts)}
    d.update(kw)
    return d

FINISHED_EVENTS = [
    ev("status_update", FUTURE + 3000, status_update={"agent_status": "stopped", "brief": "Cue finished working"}),
    ev("assistant_message", FUTURE + 2000, assistant_message={"content": "Done: the answer is 42."}),
    ev("status_update", FUTURE + 1000, status_update={"agent_status": "running", "brief": "Cue is running"}),
]

# 1. SDK contract ------------------------------------------------------------

def test_sdk_contract_complete(adapter):
    for m in ("discover_capabilities", "authorize", "revoke", "health_check", "submit",
              "get_status", "collect_result", "cancel", "continue_task"):
        assert callable(getattr(adapter, m)), m
    assert adapter.adapter_type == "rest"
    with pytest.raises(UnsupportedCapability):
        adapter.stream_events(BOUND)

# 2. Auth & credential resolution ---------------------------------------------

def test_authorize_ok(adapter, fake):
    out = adapter.authorize()
    assert out["status"] == "authorized" and out["account_email"] == "user@example.com"
    # the key went in the header of the real (mock) request only
    assert KEY not in json.dumps(out)

def test_authorize_missing_env(monkeypatch):
    monkeypatch.delenv("MANUS_TEST_KEY", raising=False)
    a = ManusCueAdapter("cue", config={"secret_ref": "env:MANUS_TEST_KEY", "agent_task_id": BOUND},
                        transport=httpx.MockTransport(FakeManus().handler))
    with pytest.raises(ManusConfigError):
        a.authorize()

def test_vault_ref_not_faked(monkeypatch):
    a = ManusCueAdapter("cue", config={"secret_ref": "vault://amos/cue/key", "agent_task_id": BOUND},
                        transport=httpx.MockTransport(FakeManus().handler))
    with pytest.raises(ManusConfigError) as ei:
        a.authorize()
    assert "not implemented" in str(ei.value)

def test_no_secret_ref_and_bad_ref():
    with pytest.raises(ManusConfigError):
        ManusCueAdapter("cue", config={"agent_task_id": BOUND}).authorize()
    with pytest.raises(ValueError):
        ManusCueAdapter("cue", config={"secret_ref": "sk-plaintext-not-a-ref"}).authorize()

def test_health_states(adapter, fake, monkeypatch):
    assert adapter.health_check().status == "healthy"
    fake.fail["user.me"] = ("status", 401)
    assert adapter.health_check().status == "unhealthy"
    monkeypatch.delenv("MANUS_TEST_KEY", raising=False)
    assert adapter.health_check().status == "unknown"

# 3. Discovery & binding -------------------------------------------------------

def test_discover_agents_filters_persona(adapter):
    agents = adapter.discover_agents()
    assert [a["agent_task_id"] for a in agents] == [BOUND, "agent-task-002"]
    assert "PERSONA" not in json.dumps(agents) and "about" not in json.dumps(agents)

def test_check_binding(adapter, monkeypatch):
    assert adapter.check_binding()["bound"] is True
    other = ManusCueAdapter("cue", config={"secret_ref": "env:MANUS_TEST_KEY", "agent_task_id": "missing-id"},
                            transport=adapter._transport)
    assert other.check_binding()["bound"] is False

def test_submit_uses_bound_id_only(adapter, fake):
    r = adapter.submit({"task_id": "amos-1", "objective": "hello", "agent_id": "cue",
                        "manus_task_id": "SOME-OTHER-TASK"})
    assert r.provider_ref == BOUND and r.status == "running"
    assert len(fake.posts_to("task.sendMessage")) == 1

def test_unbound_adapter_refuses(monkeypatch):
    monkeypatch.setenv("MANUS_TEST_KEY", KEY)
    a = ManusCueAdapter("cue", config={"secret_ref": "env:MANUS_TEST_KEY"},
                        transport=httpx.MockTransport(FakeManus().handler))
    with pytest.raises(ManusConfigError):
        a.submit({"task_id": "x", "objective": "hi"})

def test_wrong_ref_refused(adapter):
    with pytest.raises(ManusAPIError):
        adapter.get_status("some-other-task")

# 4/5. Submit, status, result, continue ----------------------------------------

def test_full_turn_and_envelope(adapter, fake):
    fake.task_status = "stopped"
    fake.events = list(FINISHED_EVENTS)
    fake.artifacts = [
        {"id": "art-1", "task_id": BOUND, "filename": "report.pdf", "display_name": "Report",
         "content_type": "application/pdf", "type": "documents",
         "url": "https://cdn.example.com/f/report.pdf?Policy=abc&Signature=SECRET-SIG"},
        {"id": "art-2", "task_id": "another-task", "filename": "nope.txt", "display_name": "Nope",
         "content_type": "text/plain", "type": "others", "url": "https://cdn.example.com/x"},
    ]
    r = adapter.submit({"task_id": "amos-9", "objective": "make a report"})
    assert r.status == "running"
    st = adapter.get_status(r.provider_ref)
    assert st["status"] == "succeeded" and st["stop_reason"] == "finished" and st["manus_status"] == "stopped"
    res = adapter.collect_result(r.provider_ref)
    schema = json.loads((Path(__file__).parent.parent / "schemas" / "result-envelope.schema.json").read_text())
    jsonschema.validate(res, schema)
    assert res["task_id"] == "amos-9" and res["summary"] == "Done: the answer is 42."
    assert res["artifacts"] == [] and any("sha256" in w for w in res["warnings"])
    assert any("art-1" in w and "report.pdf" in w for w in res["warnings"])  # discovered, enumerated, not silent
    arts = adapter.list_artifacts(r.provider_ref)
    assert [a["artifact_id"] for a in arts] == ["art-1"]  # other task's artifact filtered out
    assert arts[0]["verification_status"] == "discovered_unverified"
    assert arts[0]["sha256"] is None and arts[0]["size_bytes"] is None  # never fabricated
    assert arts[0]["url"] == "https://cdn.example.com/f/report.pdf"  # signature stripped
    assert "SECRET-SIG" not in json.dumps(arts) and "SECRET-SIG" not in json.dumps(res)

def test_running_status_and_collect_not_faked(adapter, fake):
    fake.task_status = "running"
    r = adapter.submit({"task_id": "amos-2", "objective": "long task"})
    assert adapter.get_status(r.provider_ref)["status"] == "running"
    assert adapter.collect_result(r.provider_ref)["status"] == "running"  # no fake envelope

def test_continue_task(adapter, fake):
    fake.task_status = "stopped"
    fake.events = list(FINISHED_EVENTS)
    adapter.submit({"task_id": "amos-3", "objective": "first"})
    out = adapter.continue_task(BOUND, "second turn please")
    assert out["status"] == "running" and len(fake.posts_to("task.sendMessage")) == 2

# 6. Cancel semantics ------------------------------------------------------------

def test_cancel(adapter, fake):
    out = adapter.cancel(BOUND)
    assert out["status"] == "cancelled" and out["manus_status"] == "stopped"
    assert "resumed" in out["note"]  # honest: the main task is not destroyed

def test_cancel_not_running_reports_current(adapter, fake):
    fake.fail["task.stop"] = ("status", 400)
    fake.handler  # noqa
    # simulate failed_precondition body instead of generic error
    orig = fake.handler
    def handler(req):
        if req.url.path.endswith("task.stop"):
            return httpx.Response(400, json={"ok": False, "error": {"code": "failed_precondition", "message": "not running"}})
        return orig(req)
    adapter._client = None
    adapter._transport = httpx.MockTransport(handler)
    fake.task_status = "stopped"
    fake.events = list(FINISHED_EVENTS)
    adapter.submit({"task_id": "amos-cx", "objective": "turn that finished"})  # turn context for attribution
    out = adapter.cancel(BOUND)
    assert out["status"] == "succeeded"  # current status, not a fake cancelled

# 7. Waiting states ---------------------------------------------------------------

def _waiting_events(kind, event_id="evt-1"):
    detail = {"waiting_for_event_id": event_id}
    if kind == "ask":
        detail["waiting_for_event_type"] = "messageAskUser"
    elif kind == "confirm":
        detail["waiting_for_event_type"] = "toolConfirm"
        detail["confirm_input_schema"] = {"type": "object"}
    else:
        detail["waiting_for_event_type"] = "somethingNew"
    return [ev("status_update", FUTURE, status_update={"agent_status": "waiting", "status_detail": detail})]

def test_waiting_ask(adapter, fake):
    adapter.submit({"task_id": "amos-wait", "objective": "turn"})  # turn marker (Rev2 fail-closed window)
    fake.task_status = "waiting"
    fake.events = _waiting_events("ask")
    st = adapter.get_status(BOUND)
    assert st["status"] == "waiting_user" and st["waiting_kind"] == "ask"
    # answering an ask is a plain message
    out = adapter.continue_task(BOUND, "my answer")
    assert out["status"] == "running" and len(fake.posts_to("task.sendMessage")) == 2  # submit + answer

def test_waiting_confirm_blocks_plain_message(adapter, fake):
    adapter.submit({"task_id": "amos-wait", "objective": "turn"})  # turn marker (Rev2)
    fake.task_status = "waiting"
    fake.events = _waiting_events("confirm", event_id="evt-77")
    st = adapter.get_status(BOUND)
    assert st["status"] == "waiting_user" and st["waiting_kind"] == "confirm_action"
    assert st["waiting_for_event_id"] == "evt-77"
    out = adapter.continue_task(BOUND, "sure, go ahead")  # plain text must NOT confirm
    assert out["status"] == "waiting_user" and len(fake.posts_to("task.sendMessage")) == 1  # submit only
    assert fake.posts_to("task.confirmAction") == []
    out2 = adapter.continue_task(BOUND, {"type": "confirm_action", "event_id": "evt-77", "input": {"ok": True}})
    assert out2["status"] == "running" and len(fake.posts_to("task.confirmAction")) == 1

def test_waiting_unknown_kind(adapter, fake):
    fake.task_status = "waiting"
    fake.events = _waiting_events("mystery")
    st = adapter.get_status(BOUND)
    assert st["status"] == "waiting_user" and st["waiting_kind"] == "unknown_waiting"

# 8. Unknown / terminal evidence states --------------------------------------------

def test_unknown_and_deleted_and_error(adapter, fake):
    fake.task_status = "melted"  # unrecognized future status
    assert adapter.get_status(BOUND)["status"] == "unknown"
    fake.task_status = "deleted"
    out = adapter.get_status(BOUND)
    assert out["status"] == "unknown" and out["stop_reason"] == "deleted"
    fake.task_status = "error"
    out = adapter.get_status(BOUND)
    assert out["status"] == "failed" and out["stop_reason"] == "manus_error"

def test_stopped_without_evidence_is_unknown(adapter, fake):
    fake.task_status = "stopped"
    fake.events = [ev("status_update", FUTURE, status_update={"agent_status": "stopped", "brief": "idle"})]
    out = adapter.get_status(BOUND)
    # no submit happened in this adapter instance -> no turn context at all
    assert out["status"] == "unknown" and out["stop_reason"] == "stopped_no_turn_context"

def test_error_message_means_failed(adapter, fake):
    fake.task_status = "stopped"
    adapter.submit({"task_id": "amos-err", "objective": "will fail"})
    fake.events = [ev("error_message", FUTURE, error_message={"message": "boom"})]
    assert adapter.get_status(BOUND)["status"] == "failed"

# 9/10/11. HTTP errors, timeouts, bad JSON, pagination -------------------------------

def test_http_error_mapping(adapter, fake):
    fake.fail["user.me"] = ("status", 401)
    with pytest.raises(ManusAuthError):
        adapter.authorize()
    fake.fail["user.me"] = ("status", 403)
    with pytest.raises(ManusAuthError):
        adapter.authorize()
    fake.fail.clear()
    fake.fail["task.detail"] = ("status", 404)
    assert adapter.get_status(BOUND)["status"] == "unknown"
    fake.fail["task.detail"] = ("status", 429)
    with pytest.raises(ManusRateLimitError):
        adapter.get_status(BOUND)
    fake.fail["task.detail"] = ("status", 500)
    with pytest.raises(ManusAPIError):
        adapter.get_status(BOUND)

def test_submit_5xx_is_outcome_unknown(adapter, fake):
    fake.fail["task.sendMessage"] = ("status", 503)
    r = adapter.submit({"task_id": "amos-5", "objective": "risky"})
    assert r.status == "outcome_unknown"

def test_submit_timeout_is_outcome_unknown_no_retry(adapter, fake):
    fake.fail["task.sendMessage"] = ("timeout",)
    r = adapter.submit({"task_id": "amos-6", "objective": "risky"})
    assert r.status == "outcome_unknown"
    assert len(fake.posts_to("task.sendMessage")) == 1  # exactly one attempt, no auto-retry

def test_read_timeout_raises_transport(adapter, fake):
    fake.fail["task.detail"] = ("timeout",)
    with pytest.raises(ManusTransportError):
        adapter.get_status(BOUND)

def test_bad_json(adapter, fake):
    fake.fail["user.me"] = ("badjson",)
    with pytest.raises(ManusAPIError):
        adapter.authorize()

def test_pagination_in_collect(adapter, fake):
    fake.task_status = "stopped"
    page1 = [ev("status_update", FUTURE + 3000, status_update={"agent_status": "stopped", "brief": "done"})]
    page2 = [ev("assistant_message", FUTURE + 2000, assistant_message={"content": "paged result"})]
    fake.msg_pages = [(page1, "1"), (page2, None)]
    adapter.submit({"task_id": "amos-7", "objective": "paged"})
    # get_status sees only page 1 (no finishing evidence) -> unknown is honest;
    # collect_result follows the cursor and finds the reply.
    res = adapter.collect_result(BOUND)
    assert res["summary"] == "paged result" and res["status"] == "succeeded"

# 12/13. Sensitive-data filtering & leak checks ---------------------------------------

def test_attachments_and_key_never_leak(adapter, fake):
    fake.task_status = "stopped"
    signed = "https://private.example.com/up/file.mp4?Policy=ZZZ&Signature=TOPSECRET"
    fake.events = [
        ev("assistant_message", FUTURE + 2000, assistant_message={"content": "all good"}),
        ev("user_message", FUTURE + 1000, user_message={"content": "see file",
           "attachments": [{"filename": "f.mp4", "content_type": "video/mp4", "url": signed}]}),
    ]
    adapter.submit({"task_id": "amos-8", "objective": "check"})
    res = adapter.collect_result(BOUND)
    blob = json.dumps(res)
    assert "TOPSECRET" not in blob and "private.example.com" not in blob and KEY not in blob

def test_exceptions_never_contain_key(adapter, fake):
    fake.fail["task.sendMessage"] = ("status", 401)
    with pytest.raises(ManusAuthError) as ei:
        adapter.submit({"task_id": "amos-10", "objective": "x"})
    assert KEY not in str(ei.value) and KEY not in repr(ei.value)

# 14. Idempotency honesty --------------------------------------------------------------

def test_no_fake_idempotency(adapter, fake):
    adapter.submit({"task_id": "amos-11", "objective": "once"})
    adapter.submit({"task_id": "amos-11", "objective": "once"})
    # Current documented behaviour: each submit is a real sendMessage call.
    # The adapter must not claim deduplication it does not have.
    assert len(fake.posts_to("task.sendMessage")) == 2
    assert adapter._turns[BOUND]["amos_task_id"] == "amos-11"  # in-memory marker only

def test_revoke(adapter):
    out = adapter.revoke()
    assert out["status"] == "revoked_local" and out["remote_credential_revoked"] is False

# R1-1. Completion evidence for stopped -------------------------------------------

def test_stopped_assistant_only_is_unknown_and_preserved(adapter, fake):
    fake.task_status = "stopped"
    adapter.submit({"task_id": "amos-r1", "objective": "hi"})
    # reply exists, but NO lifecycle event closes the turn -> not success
    fake.events = [
        ev("assistant_message", FUTURE + 2000, assistant_message={"content": "unverified reply"}),
        ev("status_update", FUTURE + 1000, status_update={"agent_status": "running", "brief": "working"}),
    ]
    st = adapter.get_status(BOUND)
    assert st["status"] == "unknown" and st["stop_reason"] == "stopped_unclassified"
    res = adapter.collect_result(BOUND)
    assert res["status"] == "unknown" and "protocol_version" not in res  # not an envelope
    assert res["available_result"]["summary"] == "unverified reply"
    assert res["available_result"]["verified"] is False

def test_stopped_old_turn_events_not_attributed(adapter, fake):
    fake.task_status = "stopped"
    # a complete, finished turn from LONG BEFORE this submit (timestamps predate the marker)
    fake.events = json.loads(json.dumps(FINISHED_EVENTS))  # deep copy: do not mutate the shared fixture data
    for e in fake.events:
        e["timestamp"] = "1000"
    adapter.submit({"task_id": "amos-r2", "objective": "new turn"})
    st = adapter.get_status(BOUND)
    assert st["status"] == "unknown"

def test_stopped_finishing_event_without_activity_is_unknown(adapter, fake):
    fake.task_status = "stopped"
    adapter.submit({"task_id": "amos-r3", "objective": "hi"})
    # a stop lifecycle event lands in the window, but the turn never ran
    fake.events = [ev("status_update", FUTURE, status_update={"agent_status": "stopped", "brief": "idle stop"})]
    st = adapter.get_status(BOUND)
    assert st["status"] == "unknown" and st["stop_reason"] == "stopped_unclassified"

def test_unknown_event_type_newest_is_unknown(adapter, fake):
    fake.task_status = "stopped"
    adapter.submit({"task_id": "amos-r4", "objective": "hi"})
    fake.events = [
        ev("some_future_event", FUTURE + 3000, future={"x": 1}),
        ev("assistant_message", FUTURE + 2000, assistant_message={"content": "reply"}),
        ev("status_update", FUTURE + 1000, status_update={"agent_status": "stopped", "brief": "finished"}),
    ]
    st = adapter.get_status(BOUND)
    assert st["status"] == "unknown"

def test_user_stop_event_is_unknown_not_cancelled(adapter, fake):
    fake.task_status = "stopped"
    adapter.submit({"task_id": "amos-r5", "objective": "hi"})
    fake.events = [ev("user_stop", FUTURE, user_stop={})]
    st = adapter.get_status(BOUND)
    assert st["status"] == "unknown" and st["stop_reason"] == "user_stop_event"

# R1-3. Artifact discovery vs verification ------------------------------------------

def test_no_artifacts_no_warning(adapter, fake):
    fake.task_status = "stopped"
    fake.events = list(FINISHED_EVENTS)
    fake.artifacts = []
    adapter.submit({"task_id": "amos-r6", "objective": "plain"})
    res = adapter.collect_result(BOUND)
    assert res["status"] == "succeeded" and res["warnings"] == []

# R1-4. continue_task outcome unification ---------------------------------------------

def test_continue_timeout_and_5xx_are_outcome_unknown(adapter, fake):
    fake.fail["task.sendMessage"] = ("timeout",)
    assert adapter.continue_task(BOUND, "more")["status"] == "outcome_unknown"
    assert len(fake.posts_to("task.sendMessage")) == 1  # no auto-retry
    fake.fail["task.sendMessage"] = ("status", 503)
    assert adapter.continue_task(BOUND, "more")["status"] == "outcome_unknown"

def test_continue_errors_keep_their_types(adapter, fake):
    fake.fail["task.sendMessage"] = ("status", 429)
    with pytest.raises(ManusRateLimitError):
        adapter.continue_task(BOUND, "more")
    fake.fail["task.sendMessage"] = ("status", 401)
    with pytest.raises(ManusAuthError):
        adapter.continue_task(BOUND, "more")

def test_continue_unrecognized_delivery_status(adapter, fake):
    fake.send_status = "mysterious"  # HTTP 200, unclear business outcome
    out = adapter.continue_task(BOUND, "more")
    assert out["status"] == "outcome_unknown" and out["manus_delivery_status"] == "mysterious"

def test_confirm_action_timeout_is_outcome_unknown(adapter, fake):
    fake.task_status = "waiting"
    fake.events = _waiting_events("confirm", event_id="evt-9")
    fake.fail["task.confirmAction"] = ("timeout",)
    out = adapter.continue_task(BOUND, {"type": "confirm_action", "event_id": "evt-9", "input": {}})
    assert out["status"] == "outcome_unknown"

def test_confirm_action_rereads_status(adapter, fake):
    fake.task_status = "waiting"
    fake.events = _waiting_events("confirm", event_id="evt-10")
    out = adapter.continue_task(BOUND, {"type": "confirm_action", "event_id": "evt-10", "input": {}})
    # fake flips to running on confirm; the adapter must report the re-read state
    assert out["status"] == "running" and "re-read" in out["note"]

# R1-5. Revoke semantics ------------------------------------------------------------------

def test_revoke_blocks_requests_and_health(adapter, fake, monkeypatch):
    adapter.authorize()
    adapter.revoke()
    assert adapter.health_check().status == "unknown"
    with pytest.raises(ManusConfigError):
        adapter.submit({"task_id": "amos-r7", "objective": "blocked"})
    # re-authorization restores operation
    adapter.authorize()
    r = adapter.submit({"task_id": "amos-r7", "objective": "works again"})
    assert r.status == "running"
