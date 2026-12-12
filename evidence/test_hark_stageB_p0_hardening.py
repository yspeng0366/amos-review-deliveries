"""P0 gap hardening tests (Nuwax gap list 2026-12-12, items 1-8).

Fake material only, no network. Run: python3 -m pytest this file,
or plain python3 (mini runner at bottom).
"""
import hashlib
import os
import sqlite3
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hark_stageB_transport_mock as transport_mod
from hark_stageB_transport_mock import AttemptLedger, LedgerError, OfflineClient

FAKE = "fake-secret-value-for-offline-test"
HEALTH_OK = (200, {"ok": True})
SEND_OK = (200, {"task_ref": "t1", "state": "queued"})


def make(script, ledger_path, now=None, wall=None):
    calls = []
    now = [0.0] if now is None else now
    wall = [1000.0] if wall is None else wall
    script = list(script)

    def transport(method, path, headers, body):
        calls.append((method, path))
        action = script.pop(0)
        return action() if callable(action) else action

    client = OfflineClient(
        transport, lambda: FAKE,
        clock=lambda: now[0],
        sleep=lambda s: now.__setitem__(0, now[0] + s),
        ledger_path=ledger_path,
        wall_clock=lambda: wall[0])
    return client, calls, now, wall


def fresh_ledger():
    d = tempfile.mkdtemp(prefix="hark-p0-")
    os.chmod(d, 0o700)
    return os.path.join(d, "attempts.db")


def posts(calls):
    return [c for c in calls if c[0] == "POST"]


# P0-1/P0-2: claim recorded, process dies before/after POST with no
# result row. Restart must yield explicit unknown, zero re-POST.
def test_claim_then_crash_restart_unknown_zero_repost():
    path = fresh_ledger()
    assert AttemptLedger(path).claim("k1") is True
    client, calls, _, _ = make([HEALTH_OK, SEND_OK], path)
    assert client.health() is True
    out = client.send_once("marker", "k1")
    assert out["state"] == "unknown"
    assert out["reason"] == "duplicate_suppressed"
    assert posts(calls) == []


# P0-2b (R1-1): real post-POST/pre-result-persistence crash.
# Child process performs health + mock POST (accepted), then dies
# via os._exit before any result persistence. Parent restarts with
# a new client/ledger on the same key: explicit unknown, and the
# aggregate POST count across both processes stays exactly one.
def test_post_post_crash_restart_unknown_zero_second_post():
    import subprocess
    path = fresh_ledger()
    counter = os.path.join(os.path.dirname(path), "posts.log")
    here = os.path.dirname(os.path.abspath(__file__))
    child = (
        "import os, sys\n"
        f"sys.path.insert(0, {here!r})\n"
        "from hark_stageB_transport_mock import OfflineClient\n"
        f"counter = {counter!r}\n"
        "def transport(method, path_, headers, body):\n"
        "    if method == 'POST':\n"
        "        with open(counter, 'a') as fh:\n"
        "            fh.write('POST\\n'); fh.flush(); os.fsync(fh.fileno())\n"
        "        return (200, {'task_ref': 't1', 'state': 'queued'})\n"
        "    return (200, {'ok': True})\n"
        "client = OfflineClient(transport, lambda: 'fake-secret',\n"
        "                       clock=lambda: 0.0, sleep=lambda s: None,\n"
        f"                       ledger_path={path!r})\n"
        "assert client.health() is True\n"
        "out = client.send_once('marker', 'k-post-crash')\n"
        "assert out['state'] == 'accepted', out\n"
        "os._exit(0)  # death after POST, before result persistence\n")
    proc = subprocess.run([sys.executable, "-c", child],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    with open(counter) as fh:
        assert fh.read().splitlines() == ["POST"]  # exactly one POST
    # Restart: new client + ledger instance, same key.
    client, calls, _, _ = make([HEALTH_OK, SEND_OK], path)
    assert client.health() is True
    out = client.send_once("marker", "k-post-crash")
    assert out["state"] == "unknown"  # not falsely recovered success
    assert out["reason"] == "duplicate_suppressed"
    assert posts(calls) == []  # zero second POST after restart
    with open(counter) as fh:
        assert fh.read().splitlines() == ["POST"]  # aggregate still 1


# P0-3: directory entry fsynced after claim commit (R1-2:
# descriptor identity + ordering asserted, not just call count).
def test_claim_fsyncs_directory():
    import stat as stat_mod
    path = fresh_ledger()
    dir_stat = os.stat(os.path.dirname(path))
    events = []
    real_fsync = os.fsync
    real_fsync_dir = AttemptLedger._fsync_dir

    def fsync_spy(fd):
        st = os.fstat(fd)
        is_dir = stat_mod.S_ISDIR(st.st_mode)
        events.append(("fsync", is_dir, st.st_dev, st.st_ino))
        result = real_fsync(fd)
        if is_dir and (st.st_dev, st.st_ino) == \
                (dir_stat.st_dev, dir_stat.st_ino):
            # Distinct completion event, recorded only after the
            # real os.fsync(dir_fd) has returned, bound to the
            # verified ledger-directory descriptor identity.
            events.append(("dir_fsync_completed", True,
                           st.st_dev, st.st_ino))
        return result

    def fsync_dir_spy(dir_fd):
        # At directory-fsync time the claim row must already be
        # visible to an independent connection: fsync is after
        # the SQLite COMMIT, not before it.
        conn = sqlite3.connect(path)
        try:
            rows = conn.execute(
                "SELECT COUNT(*) FROM attempts").fetchone()[0]
        finally:
            conn.close()
        events.append(("dir_fsync_row_visible", rows))
        return real_fsync_dir(dir_fd)

    transport_mod.os.fsync = fsync_spy
    AttemptLedger._fsync_dir = staticmethod(fsync_dir_spy)
    try:
        assert AttemptLedger(path).claim("k2") is True
        events.append(("claim_returned", True))
    finally:
        transport_mod.os.fsync = real_fsync
        AttemptLedger._fsync_dir = staticmethod(real_fsync_dir)
    # Descriptor identity: an fsync on the ledger directory itself.
    assert ("fsync", True, dir_stat.st_dev, dir_stat.st_ino) in events
    # Explicit event order (r2 requirement): the committed row is
    # visible first, then the directory-fd fsync completes (event
    # recorded after real os.fsync(dir_fd) returns, bound to the
    # directory dev/ino), then claim() returns True.
    completed = ("dir_fsync_completed", True,
                 dir_stat.st_dev, dir_stat.st_ino)
    assert completed in events
    assert events.index(("dir_fsync_row_visible", 1)) < \
        events.index(completed) < \
        events.index(("claim_returned", True))


# P0-4: concurrent same-key claims, exactly one winner.
def test_concurrent_claims_exactly_one_winner():
    path = fresh_ledger()
    results = []

    def worker():
        try:
            results.append(AttemptLedger(path).claim("same"))
        except LedgerError:
            results.append("error")

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1
    assert results.count(False) == 15


# P0-4b: writer lock held past busy_timeout -> fail closed.
def test_busy_ledger_fails_closed():
    path = fresh_ledger()
    assert AttemptLedger(path).claim("first") is True
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        try:
            AttemptLedger(path).claim("second")
            raise AssertionError("busy claim must fail closed")
        except LedgerError:
            pass
    finally:
        holder.execute("ROLLBACK")
        holder.close()


# P0-5: tampered row state / blob type rejected.
def test_tampered_rows_fail_closed():
    for mutate in (
            "UPDATE attempts SET state='sent'",
            "UPDATE attempts SET key_hash=CAST(key_hash AS BLOB)"):
        path = fresh_ledger()
        assert AttemptLedger(path).claim("k3") is True
        conn = sqlite3.connect(path)
        conn.execute(mutate)
        conn.commit()
        conn.close()
        client, calls, _, _ = make([HEALTH_OK, SEND_OK], path)
        assert client.health() is True
        out = client.send_once("marker", "k4")
        assert out["state"] == "unknown"
        assert posts(calls) == []


# P0-6: zero-byte / garbage pre-existing ledger never rebuilt.
def test_corrupt_ledger_never_silently_rebuilt():
    for blob in (b"", b"not-a-sqlite-db" * 64):
        path = fresh_ledger()
        with open(path, "wb") as fh:
            fh.write(blob)
        os.chmod(path, 0o600)
        client, calls, _, _ = make([HEALTH_OK, SEND_OK], path)
        assert client.health() is True
        out = client.send_once("marker", "k5")
        assert out["state"] == "unknown"
        assert posts(calls) == []
        with open(path, "rb") as fh:
            assert fh.read() == blob  # untouched, not reinitialised


# P0-7: ledger unwritable -> zero POST, explicit unknown.
def test_unwritable_ledger_zero_post():
    path = fresh_ledger()
    assert AttemptLedger(path).claim("k6") is True
    os.chmod(path, 0o400)
    try:
        client, calls, _, _ = make([HEALTH_OK, SEND_OK], path)
        assert client.health() is True
        out = client.send_once("marker", "k7")
        assert out["state"] == "unknown"
        assert posts(calls) == []
    finally:
        os.chmod(path, 0o600)


# P0-8: wall jump forward (suspend/NTP) expires poll even with
# monotonic frozen; wall back-jump cannot extend past monotonic.
def test_wall_jump_forward_expires_poll():
    path = fresh_ledger()
    now, wall = [0.0], [1000.0]

    def jump():
        wall[0] += 8 * 3600  # suspend 8h, monotonic frozen
        return (200, {"task_ref": "t1", "state": "terminal",
                      "reply": "marker"})

    client, calls, _, _ = make([jump], path, now, wall)
    out = client.poll_until("t1", "marker")
    assert out["state"] == "unknown"
    assert out["reason"] == "deadline_exceeded"


def test_wall_back_jump_cannot_extend_deadline():
    path = fresh_ledger()
    now, wall = [0.0], [1000.0]

    def jump():
        now[0] += 181
        wall[0] -= 600  # NTP back-jump
        return (200, {"task_ref": "t1", "state": "terminal",
                      "reply": "marker"})

    client, calls, _, _ = make([jump], path, now, wall)
    out = client.poll_until("t1", "marker")
    assert out["state"] == "unknown"
    assert out["reason"] == "deadline_exceeded"


def test_health_wall_expiry_fail_closed():
    path = fresh_ledger()
    now, wall = [0.0], [1000.0]
    client, calls, _, _ = make([HEALTH_OK, SEND_OK], path, now, wall)
    assert client.health() is True
    wall[0] += 3600  # health window passed on wall clock
    out = client.send_once("marker", "k8")
    assert out["state"] == "unknown"
    assert posts(calls) == []


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except BaseException as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
