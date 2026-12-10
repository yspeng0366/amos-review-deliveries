"""M2-1D-D — REAL Manus/Cue end-to-end verification harness (FIX1).

DISABLED by default. Runs only when BOTH:
  - AMOS_REAL_MANUS=1 is set, and
  - MANUS_API_KEY is present in the process environment
    (presence is checked, the value is never read by test code).

Structure (preflight strictly BEFORE any real submission):
  1. All imports, the formal FastAPI app (app.api:app), TestClient
     construction and the auth header are prepared first.
  2. The scratch registry is seeded; the registry-driven adapter must
     pass health_check (user.me) AND check_binding (agent.list: the
     configured Cue Agent ID must be visible in this account) before
     anything is submitted. A binding mismatch aborts the run.
  3. Only then is THIS scratch registry's cue capability marked
     verified (evidence = this run); the production seed is untouched.
  4. The task is created through the FORMAL API
     (POST /coordinator/plan, required_agents=["cue"]), driven by the
     formal worker queue, and read back through GET /tasks/{id}.
  5. Exactly-once evidence, two independent layers:
     (a) persistence — ALL AdapterTurn rows for the child task are
         counted: exactly one submit turn, delivered; the single
         DispatchRecord is completed; the result contains the run's
         unique marker. Code audit (FIX2): submit() issues exactly
         one _request("task.sendMessage") and _request performs
         exactly one HTTP call — no retry exists at any layer — and
         each submit() creates exactly one turn, so one delivered
         turn corresponds to exactly one sendMessage HTTP request.
     (b) observation — an httpx transport-level counter wraps
         httpx.Client.request during the worker-drive window and
         counts POST task.sendMessage calls (method + endpoint
         category only; no headers, bodies, or credential material).
         The window contains exactly this run's single child task,
         so a count of 1 is attributable to it. Limitation: this is
         a harness-process observation, not a production monitor.

RERUN SAFETY: if this harness fails AFTER the plan call, a real task
may already have been submitted. Do NOT rerun blindly — first inspect
the original AMOS task and the remote state (the AMOS task id is in
the failure output). Resubmission is never automatic: dispatch
records make a re-drive poll/collect-only.
"""
import os
import uuid
import httpx
import pytest
from fastapi.testclient import TestClient
from app import registry as reg
from app.api import app
from app.db import SessionLocal
from app.models import AdapterTurn, AgentCapability, DispatchRecord, Task
from app.queue import get_queue
from app.seed_data import SEED_AGENTS
from app.tasks import TaskService
from app.worker import drive_queue

pytestmark = pytest.mark.skipif(
    not (os.environ.get("AMOS_REAL_MANUS") == "1" and os.environ.get("MANUS_API_KEY")),
    reason="real Manus verification requires AMOS_REAL_MANUS=1 and MANUS_API_KEY in the process environment",
)

def _mask(agent_id: str) -> str:
    return f"{agent_id[:4]}…{agent_id[-4:]}" if len(agent_id) > 10 else "…"

def test_real_cue_end_to_end(db, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")

    # ---- preflight: client + auth ready before any external call ----
    token = os.environ["ADMIN_BOOTSTRAP_TOKEN"]
    client = TestClient(app)
    auth = {"Authorization": f"Bearer {token}"}

    # ---- preflight: seed the scratch registry -----------------------
    for a in SEED_AGENTS:
        reg.register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
    db.commit()

    # ---- preflight: real auth + agent binding through the adapter ---
    adapter = TaskService(db).adapter_for("cue")
    health = adapter.health_check()
    assert health.status == "healthy", f"real health check not healthy: {health.status}"
    binding = adapter.check_binding()
    assert binding.get("bound") is True, \
        f"Cue agent binding not confirmed ({_mask(binding.get('agent_task_id') or '')}): {binding.get('note')}"
    bound_masked = _mask(binding["agent_task_id"])

    # ---- only now: evidence-based verification flip (scratch only) --
    cap = db.query(AgentCapability).filter_by(agent_id="cue", name="submit").one()
    cap.verified = True
    cap.evidence_url = "amos-m21dd-real-run:health_check+check_binding+coordinator-e2e"
    db.commit()
    reg.set_status(db, "cue", "configured")

    # ---- formal API planning -----------------------------------------
    marker = "AMOS-M21DD-" + uuid.uuid4().hex[:10]
    r = client.post("/coordinator/plan", headers=auth, json={
        "objective": f"Reply with exactly this marker and nothing else: {marker}",
        "required_agents": ["cue"],
    })
    assert r.status_code == 201, r.text
    planned = r.json()
    assert planned["status"] == "planned", planned
    assert len(planned["children"]) == 1, planned
    child_id = planned["children"][0]

    # ---- formal worker queue drives the real task --------------------
    # Transport-level observation window (FIX2): count real HTTP calls
    # by method + endpoint category only. The window covers exactly
    # the drive of this run's single child task.
    counts: dict[tuple[str, str], int] = {}
    original_request = httpx.Client.request

    def counting_request(self, method, url, *args, **kwargs):
        category = str(url).rstrip("/").rsplit("/", 1)[-1]
        key = (str(method).upper(), category)
        counts[key] = counts.get(key, 0) + 1
        return original_request(self, method, url, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "request", counting_request)
    outcome = drive_queue(SessionLocal, get_queue(), owner="m21dd-real", max_cycles=300)
    monkeypatch.undo()
    assert outcome["processed"] >= 1
    send_count = counts.get(("POST", "task.sendMessage"), 0)
    assert send_count == 1,         f"expected exactly 1 real task.sendMessage HTTP call, observed {send_count}: {counts}"

    # ---- assertions: state, association, exactly-once ----------------
    child = db.get(Task, child_id)
    assert child is not None and child.parent_task_id == planned["parent_task_id"]
    assert child.status == "succeeded", f"child ended {child.status}: {child.error}"
    assert child.result and marker in (child.result.get("summary") or ""), \
        "collected result does not contain the unique marker"
    assert child.provider_ref == binding["agent_task_id"], \
        f"provider_ref does not match the bound agent ({bound_masked})"
    rec = db.get(DispatchRecord, child_id)
    assert rec is not None and rec.submit_status == "completed"
    turns = db.query(AdapterTurn).filter_by(amos_task_id=child_id).all()
    assert len(turns) == 1, f"expected exactly one submit turn, found {len(turns)}"
    assert turns[0].delivery_status == "delivered"
    assert turns[0].provider_ref == binding["agent_task_id"]

    # ---- formal API read-back ----------------------------------------
    r = client.get(f"/tasks/{child_id}", headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "succeeded"
    assert marker in (body["result"] or {}).get("summary", "")
