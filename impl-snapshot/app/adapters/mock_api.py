"""Mock API Adapter — simulates a cloud agent with an official REST API.

Used ONLY to verify AMOS flows end-to-end without any real account.

Consistent state model (one behaviour table for every operation):
  state      | get_status | collect_result        | cancel     | continue_task
  -----------+------------+-----------------------+------------+------------------
  running    | running /  | envelope (final       | cancelled  | running (accepted)
             | final once |  status) and marks    |            |
             | polls done |  the job finished     |            |
  finished   | final      | envelope (final)      | final      | final (NOT accepted,
  (succeeded/|            |                       | (no-op)    |  never back to running)
   partial/  |            |                       |            |
   failed)   |            |                       |            |
  cancelled  | cancelled  | cancelled (no result) | cancelled  | cancelled (NOT accepted)
  unknown    | unknown    | unknown               | unknown    | unknown

Terminal states (finished / cancelled) never return to running.
"""
import hashlib, uuid
from datetime import datetime, timezone
from .base import BaseAdapter, AdapterHealth, SubmitResult

class MockAPIAdapter(BaseAdapter):
    adapter_type = "rest"
    def __init__(self, agent_id="mock-agent", config=None):
        super().__init__(agent_id, config)
        self.jobs: dict[str, dict] = {}

    def discover_capabilities(self):
        return [{"name": "submit", "direction": "inbound_to_agent", "verified": True,
                 "supports_status": True, "supports_result": True, "supports_cancel": True,
                 "supports_stream": False, "supports_webhook": False,
                 "notes": "Mock only — verifies AMOS flow, not a real product."}]

    def authorize(self, scopes=None):
        self._authorized = True
        return {"status": "authorized", "agent_id": self.agent_id, "scopes": scopes or [], "note": "Mock authorization, no real credentials."}

    def health_check(self):
        return AdapterHealth(status="healthy", detail="Mock adapter always healthy.")

    def submit(self, task):
        ref = f"mock-{uuid.uuid4().hex[:12]}"
        self.jobs[ref] = {"task": task, "polls": 0, "cancelled": False, "finished": None,
                          "polls_to_finish": int(task.get("mock_polls_to_finish", 1)), "inputs": []}
        return SubmitResult(provider_ref=ref, status="running", detail={"mock": True})

    def _final_status(self, job):
        obj = job["task"].get("objective", "")
        if "MOCK_FAIL" in obj: return "failed"
        if "MOCK_PARTIAL" in obj: return "partial"
        return "succeeded"

    def _state(self, job):
        if job["cancelled"]: return "cancelled"
        if job.get("finished"): return job["finished"]
        return "running"

    def get_status(self, provider_ref):
        job = self.jobs.get(provider_ref)
        if not job: return {"status": "unknown", "provider_ref": provider_ref}
        if job["cancelled"]: return {"status": "cancelled", "provider_ref": provider_ref}
        if job.get("finished"): return {"status": job["finished"], "provider_ref": provider_ref}
        job["polls"] += 1
        if job["polls"] >= job["polls_to_finish"]:
            job["finished"] = self._final_status(job)
            return {"status": job["finished"], "provider_ref": provider_ref}
        return {"status": "running", "provider_ref": provider_ref}

    def collect_result(self, provider_ref):
        job = self.jobs.get(provider_ref)
        if not job: return {"status": "unknown", "provider_ref": provider_ref}
        if job["cancelled"]: return {"status": "cancelled", "provider_ref": provider_ref, "note": "Job was cancelled; no result."}
        st = job.get("finished") or self._final_status(job)
        job["finished"] = st  # collecting a result is a terminal observation
        body = f"Mock result for: {job['task'].get('objective','')}"
        return {"protocol_version": "1.0", "task_id": job["task"].get("task_id"), "agent_id": self.agent_id,
                "provider_ref": provider_ref, "status": st, "summary": body,
                "artifacts": [{"uri": f"mock://{provider_ref}/output.txt", "media_type": "text/plain",
                               "sha256": hashlib.sha256(body.encode()).hexdigest(), "size_bytes": len(body.encode())}],
                "evidence": [{"kind": "mock_log", "reference": f"mock://{provider_ref}/log", "quote_or_observation": "Mock job executed in-process."}],
                "warnings": [], "usage": {"mock_tokens": 0},
                "completed_at": datetime.now(timezone.utc).isoformat()}

    def cancel(self, provider_ref):
        job = self.jobs.get(provider_ref)
        if not job: return {"status": "unknown", "provider_ref": provider_ref}
        state = self._state(job)
        if state != "running":
            return {"status": state, "provider_ref": provider_ref, "note": f"Job is {state} (final); cancel has no effect."}
        job["cancelled"] = True
        return {"status": "cancelled", "provider_ref": provider_ref}

    def continue_task(self, provider_ref, user_input):
        job = self.jobs.get(provider_ref)
        if not job: return {"status": "unknown", "provider_ref": provider_ref}
        state = self._state(job)
        if state != "running":
            return {"status": state, "provider_ref": provider_ref,
                    "note": f"Job is {state} (final); continuation not accepted."}
        job["inputs"].append(user_input)
        return {"status": "running", "provider_ref": provider_ref, "accepted_input": user_input}
