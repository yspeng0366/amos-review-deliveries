"""Cue waiting_user recovery Rev3 — database-backed concurrency tests.

Competing workers race the REAL production locking semantics
(acquire_lease row lock + fencing token, claim_waiting_recovery under
lease) against the shared test database:

- concurrent recovery claims: exactly one lease winner;
- duplicate terminal delivery: exactly one result_applied, one
  collect, never a resubmit;
- durable cap: competing workers cannot poll past
  WAITING_RECOVERY_CAP, attempt events never exceed the cap;
- duplicate delivery after terminal: no poll, no collect.
"""
import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import app.worker as worker_mod
from app.adapters.base import SubmitResult
from app.db import Base
from app.models import DispatchRecord, TaskEvent
from app.tasks import StaleFencing, TaskService, WAITING_RECOVERY_CAP
from app.worker import process_task


class ThreadSafeAdapter:
    def __init__(self, poll_status="waiting_user", poll_delay=0.0):
        self._lock = threading.Lock()
        self.submits = 0
        self.polls = 0
        self.collects = 0
        self.poll_status = poll_status
        self.poll_delay = poll_delay

    def submit(self, task):
        with self._lock:
            self.submits += 1
        return SubmitResult(provider_ref="prov-1", status="waiting_user")

    def get_status(self, provider_ref):
        with self._lock:
            self.polls += 1
        if self.poll_delay:
            time.sleep(self.poll_delay)  # widen the race window
        return {"status": self.poll_status, "provider_ref": provider_ref}

    def collect_result(self, provider_ref):
        with self._lock:
            self.collects += 1
        body = "recovered reply"
        return {"protocol_version": "1.0", "task_id": "x", "agent_id": "cue",
                "provider_ref": provider_ref, "status": "succeeded",
                "summary": body,
                "artifacts": [{"uri": "mock://prov-1/output.txt",
                               "media_type": "text/plain",
                               "sha256": hashlib.sha256(body.encode()).hexdigest(),
                               "size_bytes": len(body.encode())}],
                "evidence": [{"kind": "mock_log", "reference": "mock://prov-1/log",
                              "quote_or_observation": "fake"}],
                "warnings": [], "usage": {},
                "completed_at": datetime.now(timezone.utc).isoformat()}


@pytest.fixture()
def file_db(tmp_path):
    """File-backed database with a real connection pool: competing
    workers get separate connections/transactions, as in production
    (the default in-memory StaticPool shares ONE connection and
    cannot express concurrent transactions). WAL + busy_timeout give
    SQLite the writer-serialization the CAS claim relies on; on
    PostgreSQL the same code path uses FOR UPDATE + CAS."""
    engine = create_engine(
        f"sqlite:///{tmp_path}/rev3.db",
        connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _pragmas(conn, _rec):
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()

    Base.metadata.create_all(bind=engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False)
    yield maker
    engine.dispose()


def _stranded(db, adapter):
    svc = TaskService(db, adapter_factory=lambda a: adapter)
    t = svc.create("list task", agent_id="cue")
    tok = svc.acquire_lease(t.task_id, "w0")
    t = svc.dispatch(t.task_id, "w0", tok)
    assert t.status == "waiting_user"
    svc.release_lease(t.task_id, "w0", tok)
    rec = db.get(DispatchRecord, t.task_id)
    assert rec.submit_status == "submitted" and rec.provider_ref == "prov-1"
    return t.task_id


def _race(fn, n=8):
    """Run fn(i) from n threads released simultaneously; collect
    (results, exceptions) without swallowing assertion errors."""
    barrier = threading.Barrier(n)

    def run(i):
        barrier.wait(timeout=10)
        return fn(i)

    results, errors = [], []
    with ThreadPoolExecutor(max_workers=n) as ex:
        futures = [ex.submit(run, i) for i in range(n)]
        for f in futures:
            try:
                results.append(f.result(timeout=30))
            except Exception as e:  # noqa: BLE001 - asserted by caller
                errors.append(e)
    return results, errors


def test_concurrent_lease_claim_exactly_one_winner(file_db):
    adapter = ThreadSafeAdapter()
    setup = file_db()
    tid = _stranded(setup, adapter)
    setup.close()

    def claim(i):
        s = file_db()
        try:
            return TaskService(s).acquire_lease(tid, f"racer-{i}")
        finally:
            s.close()

    results, errors = _race(claim)
    assert len(results) == 1, f"lease winners: {results}"
    assert len(errors) == 7
    assert all(isinstance(e, StaleFencing) for e in errors), errors


def test_concurrent_duplicate_delivery_exactly_one_terminal(file_db, monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    adapter = ThreadSafeAdapter(poll_status="succeeded", poll_delay=0.05)
    setup = file_db()
    tid = _stranded(setup, adapter)
    setup.close()

    def deliver(i):
        s = file_db()
        try:
            return process_task(s, tid, f"worker-{i}",
                                adapter_factory=lambda a: adapter)
        finally:
            s.close()

    results, errors = _race(deliver)
    # losers either see the terminal state or lose the lease race;
    # no other failure mode is acceptable
    assert all(isinstance(e, StaleFencing) for e in errors), errors
    assert set(results) <= {"succeeded", "waiting_recovery", "waiting_user"}
    task = TaskService(file_db()).get(tid)
    assert task.status == "succeeded"
    assert adapter.submits == 1  # never resubmitted under race
    assert adapter.collects == 1  # exactly one collect
    events = TaskService(file_db()).events(tid)
    assert len([e for e in events if e.event_type == "result_applied"]) == 1
    claims = [e for e in events if e.event_type == "waiting_recovery_poll"]
    assert 1 <= len(claims) <= WAITING_RECOVERY_CAP


def test_durable_cap_enforced_under_competing_workers(file_db, monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    adapter = ThreadSafeAdapter(poll_delay=0.02)  # genuine waiting forever
    setup = file_db()
    tid = _stranded(setup, adapter)
    setup.close()
    # two attempts of headroom left before the durable cap
    seed = file_db()
    for i in range(WAITING_RECOVERY_CAP - 2):
        seed.add(TaskEvent(task_id=tid, event_type="waiting_recovery_poll",
                           detail={"attempt": i + 1}))
    seed.commit()
    seed.close()

    def deliver(i):
        s = file_db()
        try:
            return process_task(s, tid, f"worker-{i}",
                                adapter_factory=lambda a: adapter)
        finally:
            s.close()

    # two full rounds of competing deliveries
    for _ in range(2):
        results, errors = _race(deliver)
        assert all(isinstance(e, StaleFencing) for e in errors), errors
        assert set(results) <= {"waiting_recovery", "waiting_user"}

    task = TaskService(file_db()).get(tid)
    assert task.status == "waiting_user"  # parked at cap, not faked
    assert adapter.submits == 1
    assert adapter.polls == 2  # only the two claimed attempts polled
    events = TaskService(file_db()).events(tid)
    claims = [e for e in events if e.event_type == "waiting_recovery_poll"]
    assert len(claims) == WAITING_RECOVERY_CAP  # cap never exceeded
    # further competing deliveries still cannot poll past the cap
    results, errors = _race(deliver)
    assert adapter.polls == 2
    assert set(results) <= {"waiting_user"}


def test_concurrent_delivery_after_terminal_no_poll_no_collect(file_db, monkeypatch):
    monkeypatch.setattr(worker_mod, "POLL_INTERVAL", 0)
    adapter = ThreadSafeAdapter(poll_status="succeeded")
    setup = file_db()
    tid = _stranded(setup, adapter)
    setup.close()
    s = file_db()
    assert process_task(s, tid, "w1",
                        adapter_factory=lambda a: adapter) == "succeeded"
    s.close()
    polls, collects = adapter.polls, adapter.collects

    def deliver(i):
        s2 = file_db()
        try:
            return process_task(s2, tid, f"late-{i}",
                                adapter_factory=lambda a: adapter)
        finally:
            s2.close()

    results, errors = _race(deliver)
    assert errors == []
    assert results == ["succeeded"] * 8
    assert adapter.polls == polls and adapter.collects == collects
    assert adapter.submits == 1
    events = TaskService(file_db()).events(tid)
    assert len([e for e in events if e.event_type == "result_applied"]) == 1
