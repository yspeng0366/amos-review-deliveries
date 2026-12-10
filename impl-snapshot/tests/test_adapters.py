import hashlib, json
from pathlib import Path
import jsonschema, pytest
from app.adapters import ManualHandoffAdapter, MockAPIAdapter
from app.adapters.base import BaseAdapter, UnsupportedCapability

TASK = {"task_id": "t-1", "objective": "Write a haiku", "idempotency_key": "k-1", "trace_id": "tr-1"}

def test_interface_complete():
    for cls in (ManualHandoffAdapter, MockAPIAdapter):
        for m in ("discover_capabilities","authorize","revoke","health_check","submit","get_status","collect_result","cancel","continue_task"):
            assert callable(getattr(cls, m)), f"{cls.__name__} missing {m}"

def test_manual_flow():
    a = ManualHandoffAdapter("cue")
    r = a.submit(TASK)
    assert r.status == "waiting_user" and "AMOS Task Card" in r.detail["task_card"]
    assert a.get_status(r.provider_ref)["status"] == "waiting_user"
    assert a.collect_result(r.provider_ref)["status"] == "unknown"  # nothing returned yet, not faked
    a.provide_result(r.provider_ref, {"status": "succeeded", "summary": "done", "artifacts": [], "evidence": [], "completed_at": "2026-12-10T00:00:00Z"})
    res = a.collect_result(r.provider_ref)
    assert res["status"] == "succeeded" and res["summary"] == "done"
    # Round-3 rule: a returned handoff is final — cancel must NOT overwrite it.
    assert a.cancel(r.provider_ref)["status"] == "returned"
    # Cancelling a still-waiting handoff does work.
    r2 = a.submit(TASK)
    assert a.cancel(r2.provider_ref)["status"] == "cancelled"

def test_manual_authorize_stores_no_credentials():
    a = ManualHandoffAdapter("hark")
    out = a.authorize()
    assert out["status"] == "manual" and "secret" not in json.dumps(out).lower()

def test_mock_flow_and_result_schema():
    a = MockAPIAdapter("mock-agent")
    assert a.authorize(["read"])["status"] == "authorized"
    assert a.health_check().status == "healthy"
    r = a.submit(TASK)
    assert a.get_status(r.provider_ref)["status"] == "succeeded"
    res = a.collect_result(r.provider_ref)
    schema = json.loads((Path(__file__).parent.parent / "schemas" / "result-envelope.schema.json").read_text())
    jsonschema.validate(res, schema)
    art = res["artifacts"][0]
    assert art["sha256"] == hashlib.sha256(res["summary"].encode()).hexdigest()

def test_mock_fail_partial_cancel_continue():
    a = MockAPIAdapter()
    r1 = a.submit({**TASK, "task_id": "t-2", "objective": "MOCK_FAIL this"})
    assert a.collect_result(r1.provider_ref)["status"] == "failed"
    r2 = a.submit({**TASK, "task_id": "t-3", "objective": "MOCK_PARTIAL this"})
    assert a.collect_result(r2.provider_ref)["status"] == "partial"
    r3 = a.submit(TASK)
    assert a.continue_task(r3.provider_ref, "more detail")["status"] == "running"
    assert a.cancel(r3.provider_ref)["status"] == "cancelled"
    assert a.get_status(r3.provider_ref)["status"] == "cancelled"
    assert a.revoke()["status"] == "revoked"

def test_unsupported_is_standard_not_faked():
    a = ManualHandoffAdapter("today")
    with pytest.raises(UnsupportedCapability) as ei:
        a.stream_events("x")
    assert ei.value.to_result() == {"status": "unsupported", "capability": "stream"}
    # Base authorize default is unsupported for adapters without a real auth flow
    class Bare(BaseAdapter):
        def discover_capabilities(self): return []
        def health_check(self): from app.adapters.base import AdapterHealth; return AdapterHealth("unknown")
        def submit(self, task): raise NotImplementedError
        def get_status(self, ref): return {}
        def collect_result(self, ref): return {}
        def cancel(self, ref): return {}
    with pytest.raises(UnsupportedCapability):
        Bare("bare").authorize()
