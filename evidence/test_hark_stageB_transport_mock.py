import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from hark_stageB_transport_mock import OfflineClient

FAKE = "fake-secret-value-for-offline-test"


def make(script):
    calls = []
    now = [0.0]
    def transport(method, path, headers, body):
        calls.append((method, path))
        assert headers["Authorization"] == "Bearer " + FAKE
        action = script.pop(0)
        if isinstance(action, Exception):
            raise action
        return action
    client = OfflineClient(transport, lambda: FAKE,
                           clock=lambda: now[0],
                           sleep=lambda s: now.__setitem__(0, now[0] + s))
    return client, calls, now


def test_happy_path():
    c, calls, _ = make([(200, {"ok": True}),
                        (200, {"task_ref": "t1", "state": "queued"}),
                        (200, {"task_ref": "t1", "state": "running"}),
                        (200, {"task_ref": "t1", "state": "terminal",
                               "reply": "abc123"})])
    assert c.health() is True
    assert c.send_once("abc123", "k1")["state"] == "accepted"
    assert c.poll_until("t1", "abc123") == {"state": "succeeded", "polls": 2}


def test_send_response_lost_no_resend():
    c, calls, _ = make([ConnectionError("lost")])
    assert c.send_once("m", "k1")["state"] == "unknown"
    assert c.send_once("m", "k1")["reason"] == "duplicate_suppressed"
    assert len(calls) == 1  # never implicitly resent


def test_auth_failure_fail_closed():
    c, _, _ = make([(401, {"error": "no"})])
    assert c.health() is False


def test_malformed_and_empty():
    for payload in [(200, {}), (200, "junk"), (500, {"error": "x"})]:
        c, _, _ = make([payload])
        assert c.send_once("m", "k")["state"] == "unknown"


def test_poll_limit_and_deadline():
    script = [(200, {"task_ref": "t", "state": "running"})] * 12
    c, calls, now = make(script)
    r = c.poll_until("t", "m")
    assert r["state"] == "unknown" and r["polls"] == 12
    assert now[0] == 11 * 15  # 11 sleeps between 12 polls, within 180s


def test_late_reply_after_limit_not_accepted():
    script = [(200, {"task_ref": "t", "state": "running"})] * 12
    c, calls, _ = make(script)
    assert c.poll_until("t", "m")["state"] == "unknown"
    assert len(calls) == 12  # stops; a 13th (late) reply is never read


def test_reply_and_ref_mismatch():
    c, _, _ = make([(200, {"task_ref": "other", "state": "terminal",
                            "reply": "m"})])
    assert c.poll_until("t", "m")["reason"] == "task_ref_mismatch"
    c, _, _ = make([(200, {"task_ref": "t", "state": "terminal",
                            "reply": "different"})])
    assert c.poll_until("t", "m")["reason"] == "reply_mismatch"


def test_secret_never_in_log_or_repr():
    c, _, _ = make([(200, {"task_ref": "t", "state": "queued"})])
    c.send_once("m", "k")
    assert FAKE not in repr(c)
    assert all(FAKE not in entry for entry in c.log)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"{len(fns)} passed")
