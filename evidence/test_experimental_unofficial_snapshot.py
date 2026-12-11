import os
import pytest
from app.adapters.base import UnsupportedCapability
from app.adapters.experimental_unofficial import (
    ExperimentalConfigError, HarkExperimentalAdapter, XiaodouExperimentalAdapter,
    build_marker_objective, marker_of)

CFG = {"account_kind": "disposable", "account_label": "small-1", "session_env": "EXP_SESSION"}


class FakeTransport:
    def __init__(self, script):
        self.script = list(script); self.calls = []
    def __call__(self, method, path, payload, headers):
        self.calls.append((method, path, payload))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture(autouse=True)
def session(monkeypatch):
    monkeypatch.setenv("EXP_SESSION", "dummy-session-value")


def test_main_account_rejected():
    with pytest.raises(ExperimentalConfigError):
        HarkExperimentalAdapter("hark", {"account_kind": "primary", "account_label": "main"})


def test_unpinned_rejected():
    with pytest.raises(ExperimentalConfigError):
        XiaodouExperimentalAdapter("xiaodou", {"account_kind": "disposable"})


def test_no_transport_fails_closed():
    a = HarkExperimentalAdapter("hark", CFG)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    assert r.status == "failed" and r.detail["reason"] == "transport_not_configured"
    assert a.health_check().status == "unknown"


def test_awaiting_login_fails_closed(monkeypatch):
    monkeypatch.delenv("EXP_SESSION")
    t = FakeTransport([])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    assert r.detail["reason"] == "awaiting_user_login" and t.calls == []


def test_marker_roundtrip_and_exact_match():
    obj = build_marker_objective("hark")
    marker = marker_of(obj)
    t = FakeTransport([(200, {"id": "m1"}),
                       (200, {"state": "completed",
                              "messages": [{"role": "assistant", "content": marker}]})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": obj})
    assert r.status == "running" and r.provider_ref == "hark:m1"
    out = a.collect_result(r.provider_ref)
    assert out["status"] == "succeeded" and out["evidence"] == "marker_exact_match"


def test_marker_not_seen_never_succeeded():
    obj = build_marker_objective("xiaodou")
    t = FakeTransport([(200, {"message_id": "x1"}),
                       (200, {"state": "completed",
                              "messages": [{"role": "assistant", "content": "hello"}]})])
    a = XiaodouExperimentalAdapter("xiaodou", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": obj})
    assert a.collect_result(r.provider_ref)["status"] == "unknown"


def test_duplicate_submit_suppressed():
    t = FakeTransport([(200, {"id": "m1"})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    a.submit({"task_id": "t1", "objective": "hi"})
    r2 = a.submit({"task_id": "t1", "objective": "hi"})
    assert r2.detail["reason"] == "duplicate_submit_suppressed" and len(t.calls) == 1


def test_transport_failure_outcome_unknown_no_retry():
    t = FakeTransport([ConnectionError("drop")])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    assert r.status == "outcome_unknown"
    r2 = a.submit({"task_id": "t1", "objective": "hi"})
    assert r2.status == "outcome_unknown" and len(t.calls) == 1


def test_5xx_outcome_unknown_429_failed():
    a = HarkExperimentalAdapter("hark", CFG, transport=FakeTransport([(503, {})]))
    assert a.submit({"task_id": "t1", "objective": "hi"}).status == "outcome_unknown"
    b = HarkExperimentalAdapter("hark", CFG, transport=FakeTransport([(429, {})]))
    r = b.submit({"task_id": "t2", "objective": "hi"})
    assert r.status == "failed" and r.detail["reason"] == "rate_limited_no_retry"


def test_auth_rejected_and_health():
    a = HarkExperimentalAdapter("hark", CFG, transport=FakeTransport([(401, {})]))
    assert a.submit({"task_id": "t1", "objective": "hi"}).detail["reason"] == "auth_rejected"
    b = HarkExperimentalAdapter("hark", CFG, transport=FakeTransport([(200, {})]))
    assert b.health_check().status == "healthy"


def test_session_file_must_be_0600(tmp_path):
    p = tmp_path / "sess"; p.write_text("x"); os.chmod(p, 0o644)
    cfg = {"account_kind": "disposable", "account_label": "s", "session_file": str(p)}
    a = HarkExperimentalAdapter("hark", cfg, transport=FakeTransport([]))
    with pytest.raises(ExperimentalConfigError):
        a.submit({"task_id": "t1", "objective": "hi"})


def test_capabilities_unverified_and_cancel_unsupported():
    a = XiaodouExperimentalAdapter("xiaodou", CFG)
    caps = a.discover_capabilities()
    assert all(c["verified"] is False for c in caps)
    with pytest.raises(UnsupportedCapability):
        a.cancel("xiaodou:x")


def test_session_value_never_in_results():
    t = FakeTransport([(200, {"id": "m1"})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    assert "dummy-session-value" not in str(r.detail)


def test_concurrent_duplicate_submit_single_send():
    import threading, time
    calls = []
    def slow(method, path, payload, headers):
        calls.append((method, path)); time.sleep(0.05)
        return (200, {"id": "m1"})
    a = HarkExperimentalAdapter("hark", CFG, transport=slow)
    results = []
    threads = [threading.Thread(target=lambda: results.append(a.submit({"task_id": "t1", "objective": "hi"}))) for _ in range(8)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert len(calls) == 1
    assert sum(1 for r in results if r.detail.get("reason") == "duplicate_submit_suppressed") == 7


def test_outcome_unknown_recovery_poll_only_no_resend():
    t = FakeTransport([ConnectionError("drop"),
                       (200, {"state": "completed", "messages": [{"role": "assistant", "content": "ok"}]})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    assert r.status == "outcome_unknown"
    out = a.collect_result(r.provider_ref)  # read-only poll recovery
    assert [c[0] for c in t.calls] == ["POST", "GET"]  # never re-POSTs
    assert out["status"] in ("succeeded", "unknown")


def test_session_value_not_in_exception_or_health():
    def boom(method, path, payload, headers):
        raise RuntimeError("failed with headers " + str(headers))
    a = HarkExperimentalAdapter("hark", CFG, transport=boom)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    assert "dummy-session-value" not in str(r.detail)
    assert "dummy-session-value" not in str(a.health_check())


def test_poll_carries_ref_and_unknown_ref_fails_closed():
    t = FakeTransport([(200, {"id": "m1"})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    out = a.collect_result("hark:does-not-exist")
    assert out["status"] == "unknown" and out["reason"] == "unknown_provider_ref"
    assert len(t.calls) == 1  # no poll request for unknown ref
    t2 = FakeTransport([(200, {"id": "m1"}),
                        (200, {"state": "completed", "provider_ref": "hark:m1",
                               "messages": [{"role": "assistant", "content": "done"}]})])
    b = HarkExperimentalAdapter("hark", CFG, transport=t2)
    rb = b.submit({"task_id": "t1", "objective": "hi"})
    assert b.collect_result(rb.provider_ref)["status"] == "succeeded"
    assert "ref=hark%3Am1" in t2.calls[1][1] and "task_id=t1" in t2.calls[1][1]


def test_two_tasks_no_cross_success():
    # A and B interleaved; B's poll body carries A's reply without attribution to B
    t = FakeTransport([(200, {"id": "a1"}), (200, {"id": "b1"}),
                       (200, {"state": "completed", "provider_ref": "hark:a1",
                              "messages": [{"role": "assistant", "content": "for A"}]}),
                       (200, {"state": "completed",
                              "messages": [{"role": "assistant", "content": "for A"}]})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    ra = a.submit({"task_id": "ta", "objective": "task A"})
    rb = a.submit({"task_id": "tb", "objective": "task B"})
    assert a.collect_result(ra.provider_ref)["status"] == "succeeded"
    out_b = a.collect_result(rb.provider_ref)
    assert out_b["status"] == "unknown" and out_b["reason"] == "unattributable_reply"


def test_mixed_messages_result_bound_to_attributed():
    t = FakeTransport([(200, {"id": "m1"}),
                       (200, {"state": "completed", "messages": [
                           {"role": "assistant", "content": "mine", "provider_ref": "hark:m1"},
                           {"role": "assistant", "content": "theirs", "provider_ref": "hark:other"}]})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    out = a.collect_result(r.provider_ref)
    assert out["status"] == "succeeded" and out["result"] == "mine"


def test_duplicate_provider_ref_conflict_fail_closed():
    t = FakeTransport([(200, {"id": "same"}), (200, {"id": "same"})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r1 = a.submit({"task_id": "t1", "objective": "one"})
    r2 = a.submit({"task_id": "t2", "objective": "two"})
    assert r1.status == "running"
    assert r2.status == "outcome_unknown" and r2.detail["reason"] == "provider_ref_conflict"
    assert a.collect_result(r2.provider_ref)["status"] == "unknown"


def test_identity_conflict_rejected():
    t = FakeTransport([(200, {"id": "m1"}),
                       (200, {"state": "completed", "provider_ref": "hark:m1",
                              "task_id": "other-task",
                              "messages": [{"role": "assistant", "content": "x"}]})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": "hi"})
    out = a.collect_result(r.provider_ref)
    assert out["status"] == "unknown" and out["reason"] == "identity_conflict"


def _marker_adapter(body):
    obj = build_marker_objective("hark"); marker = marker_of(obj)
    body = dict(body)
    body.setdefault("messages", [{"role": "assistant", "content": marker}])
    t = FakeTransport([(200, {"id": "m1"}), (200, body)])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": obj})
    return a, r


def test_marker_identity_conflict_rejected():
    for body in ({"state": "completed", "provider_ref": "hark:other"},
                 {"state": "completed", "task_id": "other"}):
        a, r = _marker_adapter(body)
        out = a.collect_result(r.provider_ref)
        assert out["status"] == "unknown" and out["reason"] == "identity_conflict"
    obj = build_marker_objective("hark"); marker = marker_of(obj)
    t = FakeTransport([(200, {"id": "m1"}),
                       (200, {"state": "completed", "messages": [
                           {"role": "assistant", "content": marker,
                            "provider_ref": "hark:other"}]})])
    a = HarkExperimentalAdapter("hark", CFG, transport=t)
    r = a.submit({"task_id": "t1", "objective": obj})
    assert a.collect_result(r.provider_ref)["status"] == "unknown"


def test_marker_requires_terminal():
    for body in ({"state": "running"}, {}):
        a, r = _marker_adapter(body)
        out = a.collect_result(r.provider_ref)
        assert out["status"] == "running" and out["reason"] == "marker_seen_not_terminal"
