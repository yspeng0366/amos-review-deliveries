import os
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hark_stageB_transport_mock import OfflineClient

FAKE = "fake-secret-value-for-offline-test"
HEALTH_OK = (200, {"ok": True})
SEND_OK = (200, {"task_ref": "t1", "state": "queued"})


def make(script, ledger=True, now=None):
    calls = []
    now = [0.0] if now is None else now
    script = list(script)

    def transport(method, path, headers, body):
        calls.append((method, path))
        assert headers["Authorization"] == "Bearer " + FAKE
        action = script.pop(0)
        if callable(action):
            return action()
        if isinstance(action, Exception):
            raise action
        return action

    ledger_path = None
    if ledger:
        ledger_dir = tempfile.mkdtemp(prefix="hark-ledger-")
        os.chmod(ledger_dir, 0o700)
        ledger_path = os.path.join(ledger_dir, "attempts.db")
    client = OfflineClient(
        transport, lambda: FAKE,
        clock=lambda: now[0],
        sleep=lambda s: now.__setitem__(0, now[0] + s),
        ledger_path=ledger_path)
    return client, calls, now, ledger_path


def posts(calls):
    return [c for c in calls if c[0] == "POST"]


def client_for(script, ledger_path, now):
    calls = []
    script = list(script)

    def transport(method, path, headers, body):
        calls.append((method, path))
        action = script.pop(0)
        if callable(action):
            return action()
        if isinstance(action, Exception):
            raise action
        return action

    client = OfflineClient(
        transport, lambda: FAKE, clock=lambda: now[0],
        sleep=lambda s: now.__setitem__(0, now[0] + s),
        ledger_path=ledger_path)
    return client, calls


# --- original contract coverage (updated for the health gate) ---

def test_happy_path():
    c, calls, _, _ = make([HEALTH_OK, SEND_OK,
                           (200, {"task_ref": "t1", "state": "running"}),
                           (200, {"task_ref": "t1", "state": "terminal",
                                  "reply": "abc123"})])
    assert c.health() is True
    assert c.send_once("abc123", "k1")["state"] == "accepted"
    assert c.poll_until("t1", "abc123") == {"state": "succeeded", "polls": 2}


def test_send_response_lost_no_resend():
    c, calls, now, ledger = make([HEALTH_OK, ConnectionError("lost")])
    assert c.health() is True
    assert c.send_once("m", "k1")["state"] == "unknown"
    # Health was consumed/invalidated; re-health, then the durable
    # ledger still suppresses the same key with zero extra POST.
    c2, calls2 = client_for([HEALTH_OK], ledger, now)
    assert c2.health() is True
    assert c2.send_once("m", "k1")["reason"] == "duplicate_suppressed"
    assert len(posts(calls)) == 1 and posts(calls2) == []


def test_auth_failure_fail_closed():
    c, calls, _, _ = make([(401, {"error": "no"})])
    assert c.health() is False
    assert c.send_once("m", "k1")["reason"] == "health_not_verified"
    assert posts(calls) == []


def test_malformed_and_empty():
    for payload in [(200, {}), (200, "junk"), (500, {"error": "x"})]:
        c, calls, _, _ = make([HEALTH_OK, payload])
        assert c.health() is True
        assert c.send_once("m", "k")["state"] == "unknown"
        assert len(posts(calls)) == 1


def test_poll_limit_and_deadline():
    script = [(200, {"task_ref": "t", "state": "running"})] * 12
    c, calls, now, _ = make(script)
    r = c.poll_until("t", "m")
    assert r["state"] == "unknown" and r["polls"] == 12
    assert now[0] == 11 * 15  # 11 sleeps between 12 polls, within 180s


def test_late_reply_after_limit_not_accepted():
    script = [(200, {"task_ref": "t", "state": "running"})] * 12
    c, calls, _, _ = make(script)
    assert c.poll_until("t", "m")["state"] == "unknown"
    assert len(calls) == 12  # stops; a 13th (late) reply is never read


def test_reply_and_ref_mismatch():
    c, _, _, _ = make([(200, {"task_ref": "other", "state": "terminal",
                               "reply": "m"})])
    assert c.poll_until("t", "m")["reason"] == "task_ref_mismatch"
    c, _, _, _ = make([(200, {"task_ref": "t", "state": "terminal",
                               "reply": "different"})])
    assert c.poll_until("t", "m")["reason"] == "reply_mismatch"


def test_secret_never_in_log_or_repr():
    c, _, _, _ = make([HEALTH_OK, SEND_OK])
    assert c.health() is True
    c.send_once("m", "k")
    assert FAKE not in repr(c)
    assert all(FAKE not in entry for entry in c.log)


# --- B1: health gate enforced inside the client ---

def test_send_without_health_zero_post_key_not_consumed():
    c, calls, _, _ = make([HEALTH_OK, SEND_OK])
    r = c.send_once("m", "k1")
    assert r == {"state": "unknown", "reason": "health_not_verified"}
    assert calls == []  # zero transport calls at all
    # Key was not consumed: health then same key succeeds.
    assert c.health() is True
    assert c.send_once("m", "k1")["state"] == "accepted"
    assert len(posts(calls)) == 1


def test_health_false_then_send_zero_post():
    c, calls, _, _ = make([(200, {"ok": False})])
    assert c.health() is False
    assert c.send_once("m", "k1")["reason"] == "health_not_verified"
    assert posts(calls) == []


def test_health_window_expired_zero_post():
    c, calls, now, _ = make([HEALTH_OK, HEALTH_OK, SEND_OK])
    assert c.health() is True
    now[0] += 61  # health window is 60s
    assert c.send_once("m", "k1")["reason"] == "health_not_verified"
    assert posts(calls) == []
    assert c.health() is True
    assert c.send_once("m", "k1")["state"] == "accepted"


def test_send_consumes_health_second_key_needs_rehealth():
    c, calls, _, _ = make([HEALTH_OK, SEND_OK])
    assert c.health() is True
    assert c.send_once("m", "k1")["state"] == "accepted"
    assert c.send_once("m", "k2")["reason"] == "health_not_verified"
    assert len(posts(calls)) == 1


def test_transport_failure_invalidates_health():
    c, calls, _, _ = make([HEALTH_OK,
                           (200, {"task_ref": "t", "state": "running"}),
                           ConnectionError("boom")])
    assert c.health() is True
    # Poll transport failure invalidates the health state.
    assert c.poll_until("t", "m")["state"] == "unknown"
    assert c.send_once("m", "k1")["reason"] == "health_not_verified"
    assert posts(calls) == []


# --- B2: absolute deadline re-checked after transport return ---

def test_slow_poll_crossing_deadline_terminal_reply_unknown():
    now = [0.0]

    def slow_terminal():
        now[0] = 181.0  # returns after the 180s deadline
        return (200, {"task_ref": "t", "state": "terminal", "reply": "m"})

    c, calls, _, _ = make([slow_terminal], now=now)
    r = c.poll_until("t", "m")
    assert r["state"] == "unknown" and r["reason"] == "deadline_exceeded"
    assert r["state"] != "succeeded"


def test_poll_reply_exactly_at_deadline_is_expired():
    now = [0.0]

    def at_deadline():
        now[0] = 180.0  # equality is expired by definition
        return (200, {"task_ref": "t", "state": "terminal", "reply": "m"})

    c, _, _, _ = make([at_deadline], now=now)
    r = c.poll_until("t", "m")
    assert r["state"] == "unknown" and r["reason"] == "deadline_exceeded"


def test_poll_reply_just_before_deadline_succeeds():
    now = [0.0]

    def just_in_time():
        now[0] = 179.9
        return (200, {"task_ref": "t", "state": "terminal", "reply": "m"})

    c, _, _, _ = make([just_in_time], now=now)
    assert c.poll_until("t", "m")["state"] == "succeeded"


def test_slow_poll_error_crossing_deadline_unknown():
    now = [0.0]

    def slow_error():
        now[0] = 200.0
        raise ConnectionError("slow")

    c, _, _, _ = make([slow_error], now=now)
    r = c.poll_until("t", "m")
    assert r["state"] == "unknown" and r["reason"] == "deadline_exceeded"


# --- B3: durable, atomic, fail-closed idempotency ledger ---

def test_no_ledger_configured_zero_post():
    c, calls, _, _ = make([HEALTH_OK], ledger=False)
    assert c.health() is True
    assert c.send_once("m", "k1")["reason"] == "ledger_not_configured"
    assert posts(calls) == []


def test_restart_reconstruction_same_key_no_second_post():
    c, calls, now, ledger = make([HEALTH_OK, SEND_OK])
    assert c.health() is True
    assert c.send_once("m", "k1")["state"] == "accepted"
    # New client instance (simulated restart) over the same ledger.
    c2, calls2 = client_for([HEALTH_OK], ledger, now)
    assert c2.health() is True
    assert c2.send_once("m", "k1")["reason"] == "duplicate_suppressed"
    assert posts(calls2) == []


def test_cross_process_same_key_no_second_post():
    c, calls, now, ledger = make([HEALTH_OK, SEND_OK])
    assert c.health() is True
    assert c.send_once("m", "k1")["state"] == "accepted"
    count_file = os.path.join(os.path.dirname(ledger), "posts.txt")
    here = os.path.dirname(os.path.abspath(__file__))
    child = (
        "import os, sys\n"
        f"sys.path.insert(0, {here!r})\n"
        "from hark_stageB_transport_mock import OfflineClient\n"
        "def transport(method, path, headers, body):\n"
        "    if method == 'POST':\n"
        f"        open({count_file!r}, 'a').write('POST\\n')\n"
        "        return (200, {'task_ref': 'x', 'state': 'queued'})\n"
        "    return (200, {'ok': True})\n"
        f"c = OfflineClient(transport, lambda: 'fake', clock=lambda: 0.0,"
        f" sleep=lambda s: None, ledger_path={ledger!r})\n"
        "assert c.health() is True\n"
        "print(c.send_once('m', 'k1')['reason'])\n"
    )
    out = subprocess.run([sys.executable, "-c", child],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "duplicate_suppressed"
    assert not os.path.exists(count_file)  # zero POST in the child


def test_concurrent_duplicate_exactly_one_post():
    ledger_dir = tempfile.mkdtemp(prefix="hark-ledger-")
    os.chmod(ledger_dir, 0o700)
    ledger = os.path.join(ledger_dir, "attempts.db")
    post_count = [0]
    lock = threading.Lock()
    barrier = threading.Barrier(8)

    def transport(method, path, headers, body):
        if method == "POST":
            with lock:
                post_count[0] += 1
            time.sleep(0.05)  # widen the race window
            return SEND_OK
        return HEALTH_OK

    results = []

    def worker():
        client = OfflineClient(transport, lambda: FAKE,
                               clock=lambda: 0.0, sleep=lambda s: None,
                               ledger_path=ledger)
        assert client.health() is True
        barrier.wait(timeout=10)
        results.append(client.send_once("m", "same-key")["state"])

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert post_count[0] == 1
    assert results.count("accepted") == 1
    assert results.count("unknown") == 7


def test_corrupt_ledger_fail_closed_zero_post():
    ledger_dir = tempfile.mkdtemp(prefix="hark-ledger-")
    os.chmod(ledger_dir, 0o700)
    ledger = os.path.join(ledger_dir, "attempts.db")
    fd = os.open(ledger, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.write(fd, b"not a database at all" * 16)
    os.close(fd)
    c, calls = client_for([HEALTH_OK], ledger, [0.0])
    assert c.health() is True
    r = c.send_once("m", "k1")
    assert r["state"] == "unknown" and r["reason"].startswith("ledger:")
    assert posts(calls) == []


def test_loose_ledger_dir_fail_closed_zero_post():
    ledger_dir = tempfile.mkdtemp(prefix="hark-ledger-")
    os.chmod(ledger_dir, 0o755)
    ledger = os.path.join(ledger_dir, "attempts.db")
    c, calls = client_for([HEALTH_OK], ledger, [0.0])
    assert c.health() is True
    r = c.send_once("m", "k1")
    assert r["state"] == "unknown" and "ledger_dir_mode" in r["reason"]
    assert posts(calls) == []


def test_ledger_records_key_hash_not_marker_or_secret():
    c, calls, _, ledger = make([HEALTH_OK, SEND_OK])
    assert c.health() is True
    assert c.send_once("marker-xyz", "k1")["state"] == "accepted"
    with open(ledger, "rb") as fh:
        raw = fh.read()
    assert b"marker-xyz" not in raw
    assert FAKE.encode() not in raw
    assert b"k1" not in raw  # only the SHA-256 of the key is stored


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"{len(fns)} passed")
