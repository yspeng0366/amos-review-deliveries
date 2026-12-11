#!/usr/bin/env python3
"""P1-A context fingerprint dedup tests (Mock/offline).

Taskbook section 2 test list:
 1. same input -> same fingerprint
 2. changing role / skills / context / task revision changes it
 3. same context retry does not re-inject
 4. lost history falls back safely (full send)
 5. concurrent same task/agent produces no conflicting state
Plus: credential-shaped fields/values rejected and absent from
prompt/logs/ledger, no cross-task/agent reuse.

Rev2 (review P1-A P0): send-vs-ledger duplicate-injection window.
Persistent intent/attempt + stable idempotency key before any send;
send-then-ledger-failure / uncertain send outcome persists
delivery_unknown and blocks automatic resend until reconciled as
confirmed-not-sent (or delivered); indeterminate history (corrupt /
malformed / hash-mismatched ledger) fails closed instead of full
resend, while definitely-no-history still plans a full send;
mark_delivered shares the same cross-instance file lock as deliver.
"""
import copy
import logging
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import context_fingerprint as cf  # noqa: E402
from context_fingerprint import (  # noqa: E402
    ContextDeduper, CredentialRejectedError, LedgerCorruptError,
    fingerprint, normalize_bundle, render_prompt,
)

# getattr fallbacks keep this file collectable against the pre-Rev2
# implementation so the new tests fail behaviourally (red evidence),
# not merely at import time.
class _MissingRev2Error(Exception):
    pass

DeliveryUnknownError = getattr(cf, "DeliveryUnknownError", _MissingRev2Error)
HistoryIndeterminateError = getattr(
    cf, "HistoryIndeterminateError", _MissingRev2Error)
SendNotDeliveredError = getattr(
    cf, "SendNotDeliveredError", _MissingRev2Error)

SECRET = "sk-" + "A" * 32


def bundle(**over):
    b = {
        "shared_context": "AMOS shared context.\nSecond line.",
        "role": {"name": "reviewer", "instructions": "Review only."},
        "skills": ["python", "sqlite"],
        "task_summary": {"title": "P1-A", "goal": "dedup context"},
        "version": {"context_revision": 1, "template_version": "v1",
                    "schema_version": 1},
    }
    b.update(over)
    return b


@pytest.fixture()
def ledger(tmp_path):
    return tmp_path / "ctxfp.sqlite3"


# 1. same input -> same fingerprint (incl. normalisation equivalence)
def test_same_input_same_fingerprint():
    assert fingerprint(bundle()) == fingerprint(bundle())
    assert len(fingerprint(bundle())) == 64
    # key order, CRLF, trailing space, skill order/dupes normalise away
    variant = bundle(
        shared_context="AMOS shared context.  \r\nSecond line.\r\n",
        skills=["sqlite", "python", "python"])
    variant = dict(reversed(list(variant.items())))
    assert fingerprint(variant) == fingerprint(bundle())


# 2. role / skills / context / task revision (and summary/version) change it
@pytest.mark.parametrize("over", [
    {"role": {"name": "implementer", "instructions": "Review only."}},
    {"skills": ["python", "sqlite", "postgres"]},
    {"shared_context": "AMOS shared context.\nChanged."},
    {"task_summary": {"title": "P1-A", "goal": "other goal"}},
    {"version": {"context_revision": 2, "template_version": "v1",
                 "schema_version": 1}},
    {"version": {"context_revision": 1, "template_version": "v2",
                 "schema_version": 1}},
])
def test_any_relevant_change_changes_fingerprint(over):
    assert fingerprint(bundle(**over)) != fingerprint(bundle())


# 3. same context retry does not re-inject
def test_retry_does_not_reinject(ledger):
    d = ContextDeduper(ledger)
    sent = []
    first = d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert first.action == "full" and first.reason == "no_history"
    assert len(sent) == 1
    for _ in range(3):
        again = d.deliver("task-1", "agent-a", bundle(), sent.append)
        assert again.action == "reference" and again.reason == "unchanged"
        assert again.payload is None
        assert again.fingerprint == first.fingerprint
    assert len(sent) == 1  # never re-injected
    assert "already delivered" in render_prompt(again)
    assert "AMOS shared context" not in render_prompt(again)


def test_changed_context_sends_incremental_only(ledger):
    d = ContextDeduper(ledger)
    sent = []
    d.deliver("task-1", "agent-a", bundle(), sent.append)
    changed = bundle(skills=["python", "sqlite", "postgres"],
                     version={"context_revision": 2,
                              "template_version": "v1", "schema_version": 1})
    dec = d.deliver("task-1", "agent-a", changed, sent.append)
    assert dec.action == "incremental"
    assert set(dec.changed_sections) == {"skills", "version"}
    assert set(dec.payload) == {"skills", "version"}
    assert dec.previous_fingerprint != dec.fingerprint
    assert len(sent) == 2
    # and the new snapshot is now the deduplicated one
    assert d.plan("task-1", "agent-a", changed).action == "reference"
    # reverting to the old bundle is a change again, not a reference
    back = d.plan("task-1", "agent-a", bundle())
    assert back.action == "incremental"


def test_no_cross_task_or_agent_reuse(ledger):
    d = ContextDeduper(ledger)
    sent = []
    d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert d.plan("task-2", "agent-a", bundle()).action == "full"
    assert d.plan("task-1", "agent-b", bundle()).action == "full"
    assert len(sent) == 1


# 4. lost / corrupted history -> safe full send
def test_missing_history_full_send(ledger):
    d = ContextDeduper(ledger)
    dec = d.plan("task-1", "agent-a", bundle())
    assert (dec.action, dec.reason) == ("full", "no_history")
    assert dec.payload == normalize_bundle(bundle())
    # history recorded, then the ledger file is lost entirely
    d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
    ledger.unlink()
    dec = ContextDeduper(ledger).plan("task-1", "agent-a", bundle())
    assert (dec.action, dec.reason) == ("full", "no_history")



def test_corrupt_ledger_history_indeterminate_fail_closed(ledger):
    # A corrupt ledger may hide a real delivery history: fail closed,
    # never auto full-resend (Rev2; pre-Rev2 sent in full here).
    ledger.write_bytes(b"this is not sqlite at all" * 16)
    d = ContextDeduper(ledger)
    with pytest.raises(HistoryIndeterminateError) as excinfo:
        d.plan("task-1", "agent-a", bundle())
    assert excinfo.value.reason == "ledger_unreadable"
    sent = []
    with pytest.raises(HistoryIndeterminateError):
        d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert sent == []  # send_fn never called


def test_hash_mismatch_history_indeterminate_fail_closed(ledger):
    d = ContextDeduper(ledger)
    d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
    conn = sqlite3.connect(ledger)
    conn.execute("UPDATE context_deliveries SET fingerprint=?",
                 ("0" * 64,))
    conn.commit(); conn.close()
    with pytest.raises(HistoryIndeterminateError) as excinfo:
        d.plan("task-1", "agent-a", bundle())
    assert excinfo.value.reason == "record_hash_mismatch"
    sent = []
    with pytest.raises(HistoryIndeterminateError):
        d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert sent == []
    # Operator-confirmed discard is the only unlock; then full resend.
    with pytest.raises(ValueError):
        d.discard_untrusted_history("task-1", "agent-a")
    d.discard_untrusted_history("task-1", "agent-a",
                                operator_confirmed=True)
    dec = d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert dec.action == "full" and len(sent) == 1


def test_malformed_record_history_indeterminate_fail_closed(ledger):
    d = ContextDeduper(ledger)
    d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
    conn = sqlite3.connect(ledger)
    conn.execute("UPDATE context_deliveries"
                 " SET section_hashes_json='not json'")
    conn.commit(); conn.close()
    with pytest.raises(HistoryIndeterminateError) as excinfo:
        d.plan("task-1", "agent-a", bundle())
    assert excinfo.value.reason == "record_malformed"
    sent = []
    with pytest.raises(HistoryIndeterminateError):
        d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert sent == []


def test_confirmed_not_sent_send_is_retried(ledger):
    # Only an explicit definite-not-sent signal unlocks automatic
    # retry; a generic exception is delivery_unknown (next tests).
    d = ContextDeduper(ledger)

    def boom(dec):
        raise SendNotDeliveredError("mock transport refused pre-send")

    with pytest.raises(SendNotDeliveredError):
        d.deliver("task-1", "agent-a", bundle(), boom)
    assert d.pending_delivery("task-1", "agent-a") is None
    sent = []
    dec = d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert dec.action == "full" and len(sent) == 1

def test_concurrent_same_task_agent_single_send(ledger):
    sent, errors, decisions = [], [], []
    lock = threading.Lock()

    def worker():
        try:
            # separate instance per thread: flock must serialise
            d = ContextDeduper(ledger)

            def send(dec):
                with lock:
                    sent.append(dec)

            decisions.append(
                d.deliver("task-1", "agent-a", bundle(), send))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors
    assert len(sent) == 1 and sent[0].action == "full"
    assert sum(1 for d in decisions if d.action == "full") == 1
    assert sum(1 for d in decisions if d.action == "reference") == 15
    assert len({d.fingerprint for d in decisions}) == 1
    conn = sqlite3.connect(ledger)
    rows = conn.execute("SELECT task_id, agent_id, context_revision,"
                        " fingerprint FROM context_deliveries").fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0][:3] == ("task-1", "agent-a", "1")
    assert rows[0][3] == decisions[0].fingerprint


def test_concurrent_different_agents_each_send(ledger):
    sent, errors = [], []
    lock = threading.Lock()

    def worker(agent):
        try:
            d = ContextDeduper(ledger)

            def send(dec):
                with lock:
                    sent.append(dec)

            d.deliver("task-1", agent, bundle(), send)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(f"agent-{i}",))
               for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors and len(sent) == 8
    assert all(d.action == "full" for d in sent)


# Credentials: rejected, and never in prompt / logs / ledger
@pytest.mark.parametrize("bad", [
    {"role": {"name": "reviewer", "api_key": "whatever"}},
    {"role": {"name": "reviewer", "nested": {"access-token": "x"}}},
    {"shared_context": f"use this key {SECRET} please"},
    {"task_summary": {"title": "t", "note": "Bearer " + "b" * 24}},
    {"skills": ["python", SECRET]},
])
def test_credential_shaped_input_rejected(ledger, bad, caplog):
    d = ContextDeduper(ledger)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(CredentialRejectedError) as excinfo:
            d.deliver("task-1", "agent-a", bundle(**bad),
                      lambda dec: pytest.fail("must not send"))
    assert SECRET not in str(excinfo.value)
    assert SECRET not in caplog.text
    assert not ledger.exists() or SECRET.encode() not in ledger.read_bytes()


def test_secret_absent_from_prompt_logs_and_ledger(ledger, caplog):
    d = ContextDeduper(ledger)
    with caplog.at_level(logging.DEBUG):
        dec = d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
    prompt = render_prompt(dec)
    assert SECRET not in prompt and SECRET not in caplog.text
    raw = ledger.read_bytes()
    assert b"AMOS shared context" not in raw  # hashes only, no content
    assert SECRET.encode() not in raw


def test_bad_bundle_shape_rejected():
    with pytest.raises(ValueError):
        fingerprint({"shared_context": "x"})
    with pytest.raises(ValueError):
        fingerprint(bundle(extra_section="nope"))
    with pytest.raises(ValueError):
        fingerprint(bundle(version={"template_version": "v1"}))
    b = copy.deepcopy(bundle())
    b["skills"] = "python"
    with pytest.raises(ValueError):
        fingerprint(b)


# ---------------------------------------------------------------------------
# Rev2 fault injection: send side effect vs SQLite ledger window
# ---------------------------------------------------------------------------

def _break_commit(monkeypatch, deduper):
    """Simulate SQLite write failure after send_fn has run."""
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("injected ledger write failure")
    monkeypatch.setattr(deduper, "_commit_delivered", fail, raising=False)


def test_send_then_ledger_write_failure_retry_does_not_resend(
        ledger, monkeypatch):
    d = ContextDeduper(ledger)
    _break_commit(monkeypatch, d)
    sent = []
    with pytest.raises(DeliveryUnknownError) as excinfo:
        d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert len(sent) == 1  # side effect happened exactly once
    key = sent[0].idempotency_key
    assert key and excinfo.value.idempotency_key == key
    # Persisted delivery_unknown, visible to a fresh instance.
    pending = ContextDeduper(ledger).pending_delivery("task-1", "agent-a")
    assert pending is not None
    assert pending["state"] == "delivery_unknown"
    assert pending["idempotency_key"] == key
    # Automatic retry (fresh instance) must not call send_fn again.
    retry_sent = []
    with pytest.raises(DeliveryUnknownError):
        ContextDeduper(ledger).deliver(
            "task-1", "agent-a", bundle(), retry_sent.append)
    assert retry_sent == []
    # Reconcile as delivered: ledger catches up, plan is reference,
    # still no second send.
    ContextDeduper(ledger).reconcile(
        "task-1", "agent-a", key, "delivered")
    assert ContextDeduper(ledger).pending_delivery(
        "task-1", "agent-a") is None
    dec = ContextDeduper(ledger).deliver(
        "task-1", "agent-a", bundle(), retry_sent.append)
    assert dec.action == "reference" and retry_sent == []


def test_send_side_effect_then_exception_is_delivery_unknown(ledger):
    d = ContextDeduper(ledger)
    sent = []

    def send_then_boom(dec):
        sent.append(dec)  # observable side effect first
        raise RuntimeError("connection dropped after injection")

    with pytest.raises(DeliveryUnknownError) as excinfo:
        d.deliver("task-1", "agent-a", bundle(), send_then_boom)
    assert len(sent) == 1
    key = sent[0].idempotency_key
    assert excinfo.value.idempotency_key == key
    # Retry blocked, even for a changed bundle (state is unknown).
    retry_sent = []
    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", bundle(), retry_sent.append)
    changed = bundle(skills=["python", "sqlite", "postgres"],
                     version={"context_revision": 2,
                              "template_version": "v1",
                              "schema_version": 1})
    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", changed, retry_sent.append)
    assert retry_sent == []
    # Only confirmed-not-sent unlocks; retry reuses the stable key
    # with a new attempt number.
    d.reconcile("task-1", "agent-a", key, "not_sent")
    dec = d.deliver("task-1", "agent-a", bundle(), retry_sent.append)
    assert dec.action == "full" and len(retry_sent) == 1
    assert retry_sent[0].idempotency_key == key
    assert retry_sent[0].attempt_no == sent[0].attempt_no + 1
    assert retry_sent[0].attempt_id != sent[0].attempt_id


def test_unknown_marking_failure_leftover_intent_still_blocks(
        ledger, monkeypatch):
    # Worst window: send lands, delivered-commit fails, and even the
    # delivery_unknown marking fails. The pre-send intent row alone
    # must block automatic resend after recovery.
    d = ContextDeduper(ledger)
    _break_commit(monkeypatch, d)

    def fail_state(*args, **kwargs):
        raise sqlite3.OperationalError("injected state write failure")
    monkeypatch.setattr(d, "_set_attempt_state", fail_state, raising=False)
    sent = []
    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert len(sent) == 1
    pending = ContextDeduper(ledger).pending_delivery("task-1", "agent-a")
    assert pending is not None
    assert pending["state"] in ("intent", "delivery_unknown")
    retry_sent = []
    with pytest.raises(DeliveryUnknownError):
        ContextDeduper(ledger).deliver(
            "task-1", "agent-a", bundle(), retry_sent.append)
    assert retry_sent == []


def test_intent_persistence_failure_never_calls_send(ledger):
    # Intent must be durable before send: if the intent write fails
    # (injected via trigger, so it bites even as root), send_fn must
    # not run and no pending attempt may be left behind.
    d = ContextDeduper(ledger)
    d.deliver("task-0", "agent-a", bundle(), lambda dec: None)
    conn = sqlite3.connect(ledger)
    conn.execute(
        "CREATE TRIGGER fail_intent BEFORE INSERT"
        " ON context_delivery_attempts"
        " BEGIN SELECT RAISE(ABORT, 'injected intent failure'); END")
    conn.commit(); conn.close()
    sent = []
    with pytest.raises(LedgerCorruptError):
        ContextDeduper(ledger).deliver(
            "task-1", "agent-a", bundle(), sent.append)
    assert sent == []
    # Rev5: a trigger is itself an unsupported schema object, so
    # reads fail closed before any send while it exists.
    with pytest.raises(HistoryIndeterminateError):
        ContextDeduper(ledger).pending_delivery("task-1", "agent-a")
    conn = sqlite3.connect(ledger)
    conn.execute("DROP TRIGGER fail_intent")
    conn.commit(); conn.close()
    dec = ContextDeduper(ledger).deliver(
        "task-1", "agent-a", bundle(), sent.append)
    assert dec.action == "full" and len(sent) == 1

def test_crash_after_send_before_ledger_blocks_resend(ledger, tmp_path):
    # Real process crash (os._exit) inside send_fn, after the side
    # effect: no cleanup runs, the intent row is all that survives.
    side_effect = tmp_path / "sent.log"
    module_dir = str(Path(__file__).resolve().parent)
    child = (
        "import os, sys\n"
        f"sys.path.insert(0, {module_dir!r})\n"
        "from context_fingerprint import ContextDeduper\n"
        f"d = ContextDeduper({str(ledger)!r})\n"
        "b = {'shared_context': 'ctx', 'role': {'name': 'r'},"
        " 'skills': ['python'], 'task_summary': {'title': 't'},"
        " 'version': {'context_revision': 1}}\n"
        "def send(dec):\n"
        f"    open({str(side_effect)!r}, 'a').write("
        "dec.idempotency_key + '\\n')\n"
        "    os._exit(3)\n"
        "d.deliver('task-1', 'agent-a', b, send)\n")
    proc = subprocess.run([sys.executable, "-c", child],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 3, proc.stderr
    keys = side_effect.read_text().splitlines()
    assert len(keys) == 1
    crashed_bundle = {
        "shared_context": "ctx", "role": {"name": "r"},
        "skills": ["python"], "task_summary": {"title": "t"},
        "version": {"context_revision": 1}}
    pending = ContextDeduper(ledger).pending_delivery("task-1", "agent-a")
    assert pending is not None
    assert pending["idempotency_key"] == keys[0]
    retry_sent = []
    with pytest.raises(DeliveryUnknownError):
        ContextDeduper(ledger).deliver(
            "task-1", "agent-a", crashed_bundle, retry_sent.append)
    assert retry_sent == []
    assert len(side_effect.read_text().splitlines()) == 1


def test_multi_instance_concurrent_recovery(ledger):
    # Create delivery_unknown, then many fresh instances race to
    # retry: all blocked, zero extra sends. After confirmed-not-sent
    # reconciliation, the same race produces exactly one send.
    d = ContextDeduper(ledger)
    sent = []

    def send_then_boom(dec):
        sent.append(dec)
        raise RuntimeError("dropped after injection")

    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", bundle(), send_then_boom)
    key = sent[0].idempotency_key

    def race(n=12):
        results, errors = [], []
        lock = threading.Lock()

        def worker():
            def send(dec):
                with lock:
                    sent.append(dec)
            try:
                dec = ContextDeduper(ledger).deliver(
                    "task-1", "agent-a", bundle(), send)
                with lock:
                    results.append(dec)
            except Exception as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        return results, errors

    results, errors = race()
    assert results == []
    assert len(errors) == 12
    assert all(isinstance(e, DeliveryUnknownError) for e in errors)
    assert len(sent) == 1  # no instance re-sent

    ContextDeduper(ledger).reconcile("task-1", "agent-a", key, "not_sent")
    results, errors = race()
    assert errors == []
    assert len(sent) == 2  # exactly one post-reconcile send
    assert sent[1].idempotency_key == key
    assert sum(1 for r in results if r.action == "full") == 1
    assert sum(1 for r in results if r.action == "reference") == 11


def test_idempotent_receiver_retry_reuses_key_and_dedups(ledger):
    # With end-to-end idempotency confirmation, retry after unknown
    # is allowed only with the same key; the receiver dedups by key
    # so the observable effect stays exactly-once.
    d = ContextDeduper(ledger)
    effects = {}

    def flaky_send(dec):
        effects.setdefault(dec.idempotency_key, dec)  # receiver dedup
        raise RuntimeError("ack lost after injection")

    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", bundle(), flaky_send)
    assert len(effects) == 1
    key = next(iter(effects))

    def good_send(dec):
        effects.setdefault(dec.idempotency_key, dec)

    # Without the idempotent-receiver declaration: still blocked.
    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", bundle(), good_send)
    # A different bundle may not ride the idempotent retry either.
    changed = bundle(shared_context="other context")
    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", changed, good_send,
                  idempotent_receiver=True)
    dec = d.deliver("task-1", "agent-a", bundle(), good_send,
                    idempotent_receiver=True)
    assert dec.action == "full" and dec.idempotency_key == key
    assert len(effects) == 1  # deduped at receiver
    assert d.pending_delivery("task-1", "agent-a") is None
    assert d.plan("task-1", "agent-a", bundle()).action == "reference"


def test_idempotency_key_stable_and_chained(ledger):
    d = ContextDeduper(ledger)
    planned = d.plan("task-1", "agent-a", bundle())
    sent = []
    dec = d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert planned.idempotency_key == dec.idempotency_key
    assert sent[0].idempotency_key == dec.idempotency_key
    assert dec.idempotency_key in render_prompt(dec)
    # A -> B -> A -> B: every logical delivery gets a distinct key,
    # so receiver-side dedup can never suppress a legit resend.
    keys = [dec.idempotency_key]
    other = bundle(skills=["python", "sqlite", "postgres"],
                   version={"context_revision": 2,
                            "template_version": "v1", "schema_version": 1})
    for b in (other, bundle(), other):
        keys.append(d.deliver("task-1", "agent-a", b,
                              lambda dec: None).idempotency_key)
    assert len(set(keys)) == 4


def test_definite_no_history_vs_indeterminate(ledger, tmp_path):
    # Missing file: definitely no history.
    dec = ContextDeduper(ledger).plan("task-1", "agent-a", bundle())
    assert (dec.action, dec.reason) == ("full", "no_history")
    # Valid ledger, history only for another task: definite for this one.
    d = ContextDeduper(ledger)
    d.deliver("task-0", "agent-a", bundle(), lambda dec: None)
    dec = d.plan("task-1", "agent-a", bundle())
    assert (dec.action, dec.reason) == ("full", "no_history")
    # Valid SQLite file with foreign tables but no delivery schema:
    # history may have existed and been lost -> indeterminate.
    foreign = tmp_path / "foreign.sqlite3"
    conn = sqlite3.connect(foreign)
    conn.execute("CREATE TABLE something_else (x TEXT)")
    conn.execute("INSERT INTO something_else VALUES ('row')")
    conn.commit(); conn.close()
    with pytest.raises(HistoryIndeterminateError):
        ContextDeduper(foreign).plan("task-1", "agent-a", bundle())
    sent = []
    with pytest.raises(HistoryIndeterminateError):
        ContextDeduper(foreign).deliver(
            "task-1", "agent-a", bundle(), sent.append)
    assert sent == []


def test_mark_delivered_concurrent_instances_serialised(ledger):
    # Direct mark_delivered shares deliver()'s cross-instance file
    # lock: concurrent writers produce one row and no errors.
    errors = []

    def worker():
        try:
            ContextDeduper(ledger).mark_delivered(
                "task-1", "agent-a", bundle())
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []
    conn = sqlite3.connect(ledger)
    rows = conn.execute("SELECT COUNT(*) FROM context_deliveries"
                        " WHERE task_id='task-1'").fetchone()[0]
    conn.close()
    assert rows == 1
    assert ContextDeduper(ledger).plan(
        "task-1", "agent-a", bundle()).action == "reference"


def test_mark_delivered_resolves_matching_unknown_only(ledger):
    d = ContextDeduper(ledger)
    sent = []

    def send_then_boom(dec):
        sent.append(dec)
        raise RuntimeError("dropped after injection")

    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", bundle(), send_then_boom)
    # Marking a different bundle delivered while unknown is pending
    # would paper over the unknown state: refused.
    with pytest.raises(DeliveryUnknownError):
        d.mark_delivered("task-1", "agent-a",
                         bundle(shared_context="other context"))
    # Marking the same bundle is a delivered confirmation: resolves.
    d.mark_delivered("task-1", "agent-a", bundle())
    assert d.pending_delivery("task-1", "agent-a") is None
    retry_sent = []
    dec = d.deliver("task-1", "agent-a", bundle(), retry_sent.append)
    assert dec.action == "reference" and retry_sent == []


def test_reconcile_rejects_wrong_key_and_bad_outcome(ledger):
    d = ContextDeduper(ledger)

    def send_then_boom(dec):
        raise RuntimeError("dropped after injection")

    with pytest.raises(DeliveryUnknownError) as excinfo:
        d.deliver("task-1", "agent-a", bundle(), send_then_boom)
    key = excinfo.value.idempotency_key
    with pytest.raises(ValueError):
        d.reconcile("task-1", "agent-a", "0" * 64, "not_sent")
    with pytest.raises(ValueError):
        d.reconcile("task-1", "agent-a", key, "maybe")
    # Still blocked after rejected reconciliations.
    with pytest.raises(DeliveryUnknownError):
        d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
    d.reconcile("task-1", "agent-a", key, "delivered")
    assert d.plan("task-1", "agent-a", bundle()).action == "reference"


def test_legacy_pre_rev2_ledger_migrates(ledger):
    # Pre-Rev2 ledger: 7-column deliveries table, no attempts table,
    # no idempotency_key column. It must keep deduplicating and gain
    # attempt tracking on the next delivery.
    normalized = normalize_bundle(bundle())
    fp = fingerprint(bundle())
    hashes_json = cf.canonical_json(cf.section_hashes(normalized))
    conn = sqlite3.connect(ledger)
    conn.execute(
        "CREATE TABLE context_deliveries ("
        " task_id TEXT NOT NULL, agent_id TEXT NOT NULL,"
        " context_revision TEXT NOT NULL, fingerprint TEXT NOT NULL,"
        " section_hashes_json TEXT NOT NULL,"
        " record_checksum TEXT NOT NULL, delivered_at TEXT NOT NULL,"
        " PRIMARY KEY (task_id, agent_id, context_revision))")
    conn.execute(
        "INSERT INTO context_deliveries VALUES (?,?,?,?,?,?,?)",
        ("task-1", "agent-a", "1", fp, hashes_json,
         cf._record_checksum("task-1", "agent-a", 1, fp, hashes_json),
         "2026-12-11T00:00:00Z"))
    conn.commit(); conn.close()
    d = ContextDeduper(ledger)
    assert d.plan("task-1", "agent-a", bundle()).action == "reference"
    changed = bundle(skills=["python", "sqlite", "postgres"],
                     version={"context_revision": 2,
                              "template_version": "v1",
                              "schema_version": 1})
    sent = []
    dec = d.deliver("task-1", "agent-a", changed, sent.append)
    assert dec.action == "incremental" and len(sent) == 1
    assert dec.idempotency_key
    assert d.plan("task-1", "agent-a", changed).action == "reference"
    conn = sqlite3.connect(ledger)
    attempts = conn.execute(
        "SELECT state, idempotency_key FROM context_delivery_attempts"
    ).fetchall()
    conn.close()
    assert attempts == [("delivered", dec.idempotency_key)]


# -- Rev3 (review P1-A-R2-1): existing file, no application schema ----

def _assert_fail_closed_no_send(path):
    sent = []
    with pytest.raises(HistoryIndeterminateError) as excinfo:
        ContextDeduper(path).plan("task-1", "agent-a", bundle())
    assert excinfo.value.reason == "ledger_schema_missing"
    with pytest.raises(HistoryIndeterminateError):
        ContextDeduper(path).deliver(
            "task-1", "agent-a", bundle(), sent.append)
    assert sent == []
    with pytest.raises(HistoryIndeterminateError):
        ContextDeduper(path).mark_delivered("task-1", "agent-a", bundle())
    assert sent == []


def test_zero_byte_existing_ledger_fail_closed(tmp_path):
    # A previously used ledger truncated to 0 bytes: the file exists,
    # so history may have been lost -- not definite no-history.
    path = tmp_path / "truncated.sqlite3"
    path.write_bytes(b"")
    assert path.exists() and path.stat().st_size == 0
    _assert_fail_closed_no_send(path)


def test_empty_sqlite_existing_ledger_fail_closed(tmp_path):
    # Valid SQLite database with no application tables at the ledger
    # path (e.g. left by a restore/init process).
    path = tmp_path / "empty.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version=1")
    conn.commit(); conn.close()
    assert path.exists() and path.stat().st_size > 0
    _assert_fail_closed_no_send(path)


@pytest.mark.parametrize("ddl", [
    # Interrupted init: attempts table created, deliveries missing
    # (empty attempts must not read as definite no-history).
    "CREATE TABLE context_delivery_attempts ("
    " attempt_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL,"
    " attempt_no INTEGER NOT NULL, task_id TEXT NOT NULL,"
    " agent_id TEXT NOT NULL, context_revision TEXT NOT NULL,"
    " fingerprint TEXT NOT NULL, section_hashes_json TEXT NOT NULL,"
    " action TEXT NOT NULL, previous_fingerprint TEXT,"
    " state TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL)",
    # Partial schema: deliveries table missing required columns.
    "CREATE TABLE context_deliveries (task_id TEXT, agent_id TEXT)",
    # Partial schema: both names present but attempts malformed.
    "CREATE TABLE context_deliveries ("
    " task_id TEXT NOT NULL, agent_id TEXT NOT NULL,"
    " context_revision TEXT NOT NULL, fingerprint TEXT NOT NULL,"
    " section_hashes_json TEXT NOT NULL,"
    " record_checksum TEXT NOT NULL, delivered_at TEXT NOT NULL,"
    " idempotency_key TEXT,"
    " PRIMARY KEY (task_id, agent_id, context_revision));"
    "CREATE TABLE context_delivery_attempts (attempt_id TEXT)",
])
def test_partial_initialization_ledger_fail_closed(tmp_path, ddl):
    path = tmp_path / "partial.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(ddl)
    conn.commit(); conn.close()
    _assert_fail_closed_no_send(path)


def test_absent_ledger_still_first_full_delivery(tmp_path):
    # The Rev3 fix must not break the definite-new-ledger path.
    path = tmp_path / "brand-new.sqlite3"
    assert not path.exists()
    sent = []
    dec = ContextDeduper(path).deliver(
        "task-1", "agent-a", bundle(), sent.append)
    assert (dec.action, dec.reason) == ("full", "no_history")
    assert len(sent) == 1
    # And the now-initialised ledger dedups normally.
    assert ContextDeduper(path).plan(
        "task-1", "agent-a", bundle()).action == "reference"


def test_operator_discard_unlocks_empty_existing_ledger(tmp_path):
    # Documented unlock: operator-confirmed discard after external
    # confirmation that a full resend is safe.
    path = tmp_path / "empty.sqlite3"
    path.write_bytes(b"")
    d = ContextDeduper(path)
    with pytest.raises(HistoryIndeterminateError):
        d.plan("task-1", "agent-a", bundle())
    d.discard_untrusted_history("task-1", "agent-a",
                                operator_confirmed=True)
    sent = []
    dec = d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert dec.action == "full" and len(sent) == 1


# -- Rev4 (review r3): positive schema allowlist identification -------

_DELIVERIES_DDL = (
    "CREATE TABLE context_deliveries ("
    " task_id TEXT NOT NULL, agent_id TEXT NOT NULL,"
    " context_revision TEXT NOT NULL, fingerprint TEXT NOT NULL,"
    " section_hashes_json TEXT NOT NULL,"
    " record_checksum TEXT NOT NULL, delivered_at TEXT NOT NULL,"
    " idempotency_key TEXT,"
    " PRIMARY KEY (task_id, agent_id, context_revision))")
_ATTEMPTS_DDL = (
    "CREATE TABLE context_delivery_attempts ("
    " attempt_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL,"
    " attempt_no INTEGER NOT NULL, task_id TEXT NOT NULL,"
    " agent_id TEXT NOT NULL, context_revision TEXT NOT NULL,"
    " fingerprint TEXT NOT NULL, section_hashes_json TEXT NOT NULL,"
    " action TEXT NOT NULL, previous_fingerprint TEXT,"
    " state TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL)")


@pytest.mark.parametrize("ddl", [
    # Six currently-checked columns but no delivered_at: the exact
    # r3 counterexample -- must fail closed BEFORE send_fn.
    "CREATE TABLE context_deliveries ("
    " task_id TEXT NOT NULL, agent_id TEXT NOT NULL,"
    " context_revision TEXT NOT NULL, fingerprint TEXT NOT NULL,"
    " section_hashes_json TEXT NOT NULL,"
    " record_checksum TEXT NOT NULL,"
    " PRIMARY KEY (task_id, agent_id, context_revision))",
    # Full column set but wrong primary key.
    "CREATE TABLE context_deliveries ("
    " task_id TEXT NOT NULL, agent_id TEXT NOT NULL,"
    " context_revision TEXT NOT NULL, fingerprint TEXT NOT NULL,"
    " section_hashes_json TEXT NOT NULL,"
    " record_checksum TEXT NOT NULL, delivered_at TEXT NOT NULL,"
    " idempotency_key TEXT, PRIMARY KEY (task_id))",
    # Extra unknown column: not a supported schema version.
    _DELIVERIES_DDL.replace("idempotency_key TEXT,",
                            "idempotency_key TEXT, surprise TEXT,"),
    # Current (8-col) deliveries without attempts: interrupted init.
    _DELIVERIES_DDL,
    # Legacy (7-col) deliveries with attempts: never a real state.
    _DELIVERIES_DDL.replace(" idempotency_key TEXT,", "")
    + ";" + _ATTEMPTS_DDL,
    # Attempts with an extra column.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL.replace(
        "updated_at TEXT NOT NULL)", "updated_at TEXT NOT NULL,"
        " surprise TEXT)"),
    # Valid schema plus a foreign table: not positively identified.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL
    + ";CREATE TABLE something_else (x TEXT)",
    # Nullable required column.
    _DELIVERIES_DDL.replace("fingerprint TEXT NOT NULL",
                            "fingerprint TEXT") + ";" + _ATTEMPTS_DDL,
])
def test_unsupported_schema_shape_fail_closed(tmp_path, ddl):
    path = tmp_path / "shape.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(ddl)
    conn.commit(); conn.close()
    _assert_fail_closed_no_send(path)


def test_supported_schemas_still_accepted(tmp_path):
    # Current schema, empty: valid empty ledger -> first full.
    cur = tmp_path / "current.sqlite3"
    conn = sqlite3.connect(cur)
    conn.executescript(
        _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL
        + ";CREATE INDEX idx_ctxfp_attempts_task"
          " ON context_delivery_attempts (task_id, agent_id, state)"
        + ";CREATE INDEX idx_ctxfp_attempts_key"
          " ON context_delivery_attempts (idempotency_key)")
    conn.commit(); conn.close()
    sent = []
    dec = ContextDeduper(cur).deliver("task-1", "agent-a", bundle(),
                                      sent.append)
    assert dec.action == "full" and len(sent) == 1
    # Legacy schema, empty: supported, migrates on first delivery.
    leg = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(leg)
    conn.executescript(_DELIVERIES_DDL.replace(
        " idempotency_key TEXT,", ""))
    conn.commit(); conn.close()
    sent = []
    dec = ContextDeduper(leg).deliver("task-1", "agent-a", bundle(),
                                      sent.append)
    assert dec.action == "full" and len(sent) == 1
    assert ContextDeduper(leg).plan(
        "task-1", "agent-a", bundle()).action == "reference"


# -- Rev5 (review r4): generated/hidden columns + schema objects ----

@pytest.mark.parametrize("ddl", [
    # Stored generated column: invisible to PRAGMA table_info,
    # breaks positional INSERT after send.
    _DELIVERIES_DDL.replace(
        "idempotency_key TEXT,",
        "idempotency_key TEXT,"
        " surprise TEXT GENERATED ALWAYS AS (task_id) STORED,")
    + ";" + _ATTEMPTS_DDL,
    # Virtual generated column on attempts.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL.replace(
        "updated_at TEXT NOT NULL)",
        "updated_at TEXT NOT NULL,"
        " surprise TEXT GENERATED ALWAYS AS (task_id) VIRTUAL)"),
    # Trigger that can alter write semantics.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL
    + ";CREATE TRIGGER trg AFTER INSERT ON context_deliveries"
      " BEGIN SELECT 1; END",
    # Extra UNIQUE index changes insert semantics.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL
    + ";CREATE UNIQUE INDEX ux_fp ON context_deliveries"
      " (fingerprint)",
    # CHECK constraint not in any supported schema.
    _DELIVERIES_DDL.replace(
        "PRIMARY KEY (task_id, agent_id, context_revision))",
        "PRIMARY KEY (task_id, agent_id, context_revision),"
        " CHECK (length(task_id) > 3))") + ";" + _ATTEMPTS_DDL,
    # DEFAULT on a column.
    _DELIVERIES_DDL.replace("delivered_at TEXT NOT NULL",
                            "delivered_at TEXT NOT NULL"
                            " DEFAULT 'x'") + ";" + _ATTEMPTS_DDL,
    # View alongside valid tables.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL
    + ";CREATE VIEW v AS SELECT task_id FROM context_deliveries",
])
def test_hidden_columns_and_schema_objects_fail_closed(tmp_path, ddl):
    path = tmp_path / "objects.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(ddl)
    conn.commit(); conn.close()
    _assert_fail_closed_no_send(path)


# -- Rev6 (review r5): exact index set incl. autoindexes --------------

@pytest.mark.parametrize("ddl", [
    # Table-level UNIQUE -> sqlite_autoindex_* invisible to the
    # filtered sqlite_master scan.
    _DELIVERIES_DDL.replace(
        "PRIMARY KEY (task_id, agent_id, context_revision))",
        "PRIMARY KEY (task_id, agent_id, context_revision),"
        " UNIQUE (fingerprint))") + ";" + _ATTEMPTS_DDL,
    # Column-level UNIQUE.
    _DELIVERIES_DDL.replace("fingerprint TEXT NOT NULL",
                            "fingerprint TEXT NOT NULL UNIQUE")
    + ";" + _ATTEMPTS_DDL,
    # Current schema missing a required named index: partial init.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL
    + ";CREATE INDEX idx_ctxfp_attempts_task"
      " ON context_delivery_attempts (task_id, agent_id, state)",
    # Known index name but partial semantics.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL
    + ";CREATE INDEX idx_ctxfp_attempts_task"
      " ON context_delivery_attempts (task_id, agent_id, state)"
      " WHERE state='intent'"
    + ";CREATE INDEX idx_ctxfp_attempts_key"
      " ON context_delivery_attempts (idempotency_key)",
    # Known index name but DESC ordering.
    _DELIVERIES_DDL + ";" + _ATTEMPTS_DDL
    + ";CREATE INDEX idx_ctxfp_attempts_task"
      " ON context_delivery_attempts (task_id DESC, agent_id, state)"
    + ";CREATE INDEX idx_ctxfp_attempts_key"
      " ON context_delivery_attempts (idempotency_key)",
])
def test_index_set_mismatch_fail_closed(tmp_path, ddl):
    path = tmp_path / "indexes.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(ddl)
    conn.commit(); conn.close()
    _assert_fail_closed_no_send(path)
