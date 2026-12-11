"""Manual Handoff Adapter (T0).

For products with no verified machine interface. It does NOT talk to the
external agent at all: it renders a task card for a human to carry over,
and accepts the human-returned result. This is a legitimate, honest
degradation level — not a fake automation.

Persistence: the API layer injects a DB-backed store (app/handoff_store.py,
over the manual_handoffs table). A plain dict may be injected in unit
tests, but formal API tasks are always persisted.

Result validation: provide_result() builds the full Result Envelope and
validates it against schemas/result-envelope.schema.json (with format
checking). Missing required fields, an invalid status, or a malformed
completed_at are rejected. There is NO default status: a result without
an explicit valid status/completed_at is refused.
"""
import uuid
import jsonschema
from .base import BaseAdapter, AdapterHealth, SubmitResult, UnsupportedCapability
from ..validation import validate_result_envelope

class ManualHandoffAdapter(BaseAdapter):
    adapter_type = "manual_handoff"
    def __init__(self, agent_id, config=None, store=None):
        super().__init__(agent_id, config)
        self.store = store if store is not None else {}

    def discover_capabilities(self):
        return [{"name": "manual_handoff", "direction": "human_handoff", "verified": True,
                 "supports_status": True, "supports_result": True, "supports_cancel": True,
                 "supports_stream": False, "supports_webhook": False,
                 "notes": "Human carries task card to the agent and returns the result. No machine API."},
                {"name": "submit", "direction": "inbound_to_agent", "verified": False,
                 "notes": "No verified machine submit; use manual_handoff."}]

    def authorize(self, scopes=None):
        return {"status": "manual", "agent_id": self.agent_id, "note": "No credentials stored. Human uses their own account."}

    def health_check(self):
        return AdapterHealth(status="unknown", detail="Manual handoff has no machine endpoint to probe.")

    def _target_agent(self, task):
        # The handoff is bound to the actual target agent named in the task,
        # falling back to the adapter's own agent_id.
        return task.get("agent_id") or self.agent_id

    def _card(self, task):
        target = self._target_agent(task)
        return (f"# AMOS Task Card\nAgent: {target}\nTask: {task.get('task_id')}\n\n"
                f"## Objective\n{task.get('objective','')}\n\n"
                f"## Instructions\nCarry this task to the target agent manually, run it there, "
                f"then return the full result (summary + artifacts + evidence) to AMOS.\n"
                f"Idempotency-Key: {task.get('idempotency_key','')}\nTrace-ID: {task.get('trace_id','')}\n")

    def submit(self, task):
        ref = f"manual-{uuid.uuid4().hex[:12]}"
        card = self._card(task)
        target = self._target_agent(task)
        self.store[ref] = {"agent_id": target, "task_id": task.get("task_id"), "objective": task.get("objective",""),
                           "task_card": card, "status": "waiting_user", "returned_result": None}
        return SubmitResult(provider_ref=ref, status="waiting_user", detail={"task_card": card, "agent_id": target})

    def get_status(self, provider_ref):
        r = self.store.get(provider_ref)
        if not r: return {"status": "unknown", "provider_ref": provider_ref}
        return {"status": r["status"], "provider_ref": provider_ref, "agent_id": r.get("agent_id")}

    def provide_result(self, provider_ref, result: dict):
        """Human returns the result. It must form a valid Result Envelope:
        status, summary and completed_at are required from the caller;
        missing/invalid values raise jsonschema.ValidationError (or
        ValueError for a missing explicit status). Nothing is persisted
        unless validation passes.
        State rule: only waiting_user may accept a result. A cancelled
        handoff rejects late returns; a returned handoff is final."""
        r = self.store.get(provider_ref)
        if not r: raise KeyError(provider_ref)
        if r["status"] != "waiting_user":
            raise ValueError(f"handoff is {r['status']}; late or duplicate results are not accepted")
        if not isinstance(result, dict) or "status" not in result:
            raise ValueError("result.status is required; no default is applied")
        if "completed_at" not in result:
            raise ValueError("result.completed_at is required; no default is applied")
        envelope = {
            "protocol_version": result.get("protocol_version", "1.0"),
            "task_id": r["task_id"],
            "agent_id": r["agent_id"],
            "provider_ref": provider_ref,
            "status": result["status"],
            "summary": result.get("summary"),
            "artifacts": result.get("artifacts"),
            "evidence": result.get("evidence"),
            "completed_at": result["completed_at"],
        }
        if result.get("warnings") is not None: envelope["warnings"] = result["warnings"]
        if result.get("usage") is not None: envelope["usage"] = result["usage"]
        if envelope["summary"] is None: raise ValueError("result.summary is required")
        if envelope["artifacts"] is None: raise ValueError("result.artifacts is required (may be an empty list)")
        if envelope["evidence"] is None: raise ValueError("result.evidence is required (may be an empty list)")
        validate_result_envelope(envelope)  # raises ValidationError on bad enum / bad date-time / missing fields
        r["returned_result"] = envelope; r["status"] = "returned"
        self.store[provider_ref] = r  # write back (required for DB-backed store)
        return {"status": "returned", "provider_ref": provider_ref}

    def collect_result(self, provider_ref):
        r = self.store.get(provider_ref)
        if not r:
            return {"status": "unknown", "provider_ref": provider_ref, "note": "No such handoff."}
        if r["status"] == "cancelled":
            # A cancelled handoff never yields a result, even if a stale
            # returned_result were present in storage.
            return {"status": "cancelled", "provider_ref": provider_ref, "note": "Handoff was cancelled; no result."}
        if r.get("returned_result") is None:
            return {"status": "unknown", "provider_ref": provider_ref, "note": "No result returned by human yet."}
        envelope = r["returned_result"]
        validate_result_envelope(envelope)  # never hand back a non-conforming result
        return envelope

    def cancel(self, provider_ref):
        r = self.store.get(provider_ref)
        if not r: return {"status": "unknown", "provider_ref": provider_ref}
        if r["status"] != "waiting_user":
            # returned is final; already-cancelled stays cancelled.
            # Never overwrite a returned result with cancelled.
            return {"status": r["status"], "provider_ref": provider_ref,
                    "note": f"Cannot cancel a handoff in state {r['status']}."}
        r["status"] = "cancelled"
        r["returned_result"] = None  # status/result invariant: cancelled => no result
        self.store[provider_ref] = r
        return {"status": "cancelled", "provider_ref": provider_ref}

    def continue_task(self, provider_ref, user_input):
        r = self.store.get(provider_ref)
        if not r: raise UnsupportedCapability("continue")
        if r["status"] in ("cancelled", "returned"):
            return {"status": r["status"], "provider_ref": provider_ref,
                    "note": f"Handoff is {r['status']} (final); continuation not accepted."}
        return {"status": r["status"], "provider_ref": provider_ref,
                "note": "Manual continuation: carry the follow-up to the agent manually.", "input": user_input}
