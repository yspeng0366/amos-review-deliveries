#!/usr/bin/env python3
"""P1-A context fingerprint dedup tests (Mock/offline).

Taskbook section 2 test list:
 1. same input -> same fingerprint
 2. changing role / skills / context / task revision changes it
 3. same context retry does not re-inject
 4. lost history falls back safely (full send)
 5. concurrent same task/agent produces no conflicting state
Plus: credential-shaped fields/values rejected and absent from
prompt/logs/ledger, corrupted ledger / hash mismatch -> full,
no cross-task/agent reuse, failed send not recorded.
"""
import copy
import logging
import sqlite3
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from context_fingerprint import (  # noqa: E402
    ContextDeduper, CredentialRejectedError, LedgerCorruptError,
    fingerprint, normalize_bundle, render_prompt,
)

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


def test_corrupt_ledger_full_send(ledger):
    ledger.write_bytes(b"this is not sqlite at all" * 16)
    d = ContextDeduper(ledger)
    dec = d.plan("task-1", "agent-a", bundle())
    assert (dec.action, dec.reason) == ("full", "ledger_unreadable")
    sent = []
    with pytest.raises(LedgerCorruptError):
        d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert len(sent) == 1 and sent[0].action == "full"  # sent in full


def test_hash_mismatch_full_send(ledger):
    d = ContextDeduper(ledger)
    d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
    conn = sqlite3.connect(ledger)
    conn.execute("UPDATE context_deliveries SET fingerprint=?",
                 ("0" * 64,))
    conn.commit(); conn.close()
    dec = d.plan("task-1", "agent-a", bundle())
    assert (dec.action, dec.reason) == ("full", "record_hash_mismatch")


def test_malformed_record_full_send(ledger):
    d = ContextDeduper(ledger)
    d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
    conn = sqlite3.connect(ledger)
    conn.execute("UPDATE context_deliveries"
                 " SET section_hashes_json='not json'")
    conn.commit(); conn.close()
    dec = d.plan("task-1", "agent-a", bundle())
    assert (dec.action, dec.reason) == ("full", "record_malformed")


def test_failed_send_is_not_recorded(ledger):
    d = ContextDeduper(ledger)

    def boom(dec):
        raise RuntimeError("mock transport down")

    with pytest.raises(RuntimeError):
        d.deliver("task-1", "agent-a", bundle(), boom)
    sent = []
    dec = d.deliver("task-1", "agent-a", bundle(), sent.append)
    assert dec.action == "full" and len(sent) == 1


# 5. concurrent same task/agent: one send, no conflicting state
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
