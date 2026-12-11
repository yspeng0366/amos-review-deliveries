"""PG-12 real crash recovery (Revision 6).

Semantics under test: deliver_pending() inserts AuditLog (savepoint) and marks
the outbox row delivered in ONE outer transaction committed at the end. A
process killed after the INSERT is flushed but before that commit must leave
NO committed AuditLog and a still-pending outbox row (atomic rollback). A
restarted deliverer process then delivers exactly once; a second replay is a
no-op. This replaces the Revision 5 manually-seeded state as PG-12 evidence.
"""
import json
import os
import signal
import subprocess
import sys

import pytest

ADMIN_URL = os.environ.get("AMOS_PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(
    not ADMIN_URL, reason="AMOS_PG_ADMIN_URL not set: PostgreSQL BLOCKED")


def _run(env, *args):
    r = subprocess.run([sys.executable, *args], capture_output=True,
                       text=True, env=env)
    print("$", sys.executable, *args, "-> rc", r.returncode)
    print(r.stdout, end="")
    if r.stderr:
        print("[stderr]", r.stderr[-2000:], end="")
    return r


def _check(env):
    r = _run(env, "tests/pg12_child.py", "check")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_pg12_sigkill_before_commit_then_restart_delivers_once():
    os.environ["AMOS_ALLOW_DESTRUCTIVE_TEST_DB"] = "1"
    sys.path.insert(0, "tests")
    from pg_guard import create_ephemeral, drop_ephemeral, verify

    url, name = create_ephemeral(ADMIN_URL)
    print("ephemeral db:", name, verify(url, name))
    env = {**os.environ, "DATABASE_URL": url,
           "AMOS_PEPPER_V1": "test-pepper",
           "ADMIN_BOOTSTRAP_TOKEN": "test-bootstrap"}
    try:
        r = _run(env, "-m", "alembic", "upgrade", "head")
        assert r.returncode == 0, r.stderr

        # 1. Real enqueue path, committed: pending outbox, no audit row yet.
        r = _run(env, "tests/pg12_child.py", "enqueue")
        assert r.returncode == 0, r.stderr
        state = _check(env)
        print("state after enqueue:", state)
        assert state == {"outbox_status": "pending", "audit_rows": 0,
                         "attempts": 0}, state

        # 2. Deliverer process SIGKILLed after AuditLog INSERT flushed,
        #    before outer commit. Hard kill: no cleanup handlers run.
        r = _run(env, "tests/pg12_child.py", "crash-deliver")
        print("crash-deliver returncode:", r.returncode,
              "(expected", -signal.SIGKILL, ")")
        assert r.returncode == -signal.SIGKILL, r.returncode
        assert "in-txn audit rows before kill: 1" in r.stdout, r.stdout

        # 3. Committed state at crash boundary: atomic rollback. The
        #    intermediate AuditLog+pending state cannot survive a crash.
        state = _check(env)
        print("state after SIGKILL (crash boundary):", state)
        assert state["outbox_status"] == "pending", state
        assert state["audit_rows"] == 0, state

        # 4. Restarted deliverer (new process) delivers exactly once.
        r = _run(env, "tests/pg12_child.py", "deliver")
        assert r.returncode == 0, r.stderr
        assert "'delivered': 1" in r.stdout, r.stdout
        state = _check(env)
        print("state after restart deliver:", state)
        assert state["outbox_status"] == "delivered", state
        assert state["audit_rows"] == 1, state

        # 5. Second replay (another new process) is idempotent: no dupes.
        r = _run(env, "tests/pg12_child.py", "deliver")
        assert r.returncode == 0, r.stderr
        assert "'delivered': 0" in r.stdout, r.stdout
        state = _check(env)
        print("state after second replay:", state)
        assert state["outbox_status"] == "delivered", state
        assert state["audit_rows"] == 1, state
        print("PG-12 real crash recovery PASS")
    finally:
        drop_ephemeral(ADMIN_URL, name)
