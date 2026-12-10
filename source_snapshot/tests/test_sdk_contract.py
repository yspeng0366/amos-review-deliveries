"""Unified SDK contract tests (M2-1D-B-R1, fix 2).

outcome_unknown is part of the shared SubmitResult contract in
app/adapters/base.py. These tests pin the vocabulary, its serialization
through the API layer's plain-dict pattern, and that the pre-existing
adapters' behaviour is unchanged (they simply never produce it).
"""
import dataclasses, json
import app.adapters.base as base
from app.adapters import ManualHandoffAdapter, MockAPIAdapter, SUBMIT_STATUSES
from app.adapters.base import SubmitResult

def test_outcome_unknown_in_unified_vocabulary():
    assert "outcome_unknown" in SUBMIT_STATUSES
    assert SUBMIT_STATUSES == ["running", "waiting_user", "waiting_external", "failed", "outcome_unknown"]
    # semantics are documented in the contract module itself
    assert "outcome_unknown" in base.__doc__
    assert "never be auto-retried" in base.__doc__.replace("  ", " ") or "auto-retried" in base.__doc__

def test_submit_result_serializes_like_api_layer():
    # app/api.py serializes SubmitResult as a plain dict:
    # {"provider_ref": r.provider_ref, "status": r.status, **r.detail}
    r = SubmitResult(provider_ref="ref-1", status="outcome_unknown", detail={"note": "verify first"})
    payload = {"provider_ref": r.provider_ref, "status": r.status, **r.detail}
    assert json.loads(json.dumps(payload))["status"] == "outcome_unknown"
    assert dataclasses.asdict(r)["status"] == "outcome_unknown"

def test_existing_adapters_unchanged_by_contract_extension():
    m = ManualHandoffAdapter("cue")
    r = m.submit({"task_id": "t", "objective": "x", "agent_id": "cue"})
    assert r.status == "waiting_user"  # unchanged M1 behaviour
    k = MockAPIAdapter("mock-agent")
    r2 = k.submit({"task_id": "t", "objective": "x"})
    assert r2.status == "running"  # unchanged M1 behaviour
    for status in (r.status, r2.status):
        assert status in SUBMIT_STATUSES and status != "outcome_unknown"
