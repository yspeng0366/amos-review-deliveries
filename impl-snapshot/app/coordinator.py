"""Muse coordinator — the planning and synthesis layer.

The coordinator is Muse's programmatic seat inside AMOS. It is a
rule-based coordinator (no LLM is wired into AMOS itself; Muse drives
it from outside through the API): it turns a user goal into a parent
task plus one child task per selected agent, dispatches children through
the TaskService, and synthesizes a result that keeps every child's
provenance, status and verification state visible.

Verification semantics (R1.1 fix 3): a child result is "verified" ONLY
when its Result Envelope carries explicit verification evidence — an
evidence item {"kind": "verification", "reference": "passed:<method>"}
("failed:<method>" -> failed_verification). A plain agent reply, an
artifact's presence, or a matching SHA256 of an artifact's bytes are
NOT verification of the result's content. States: verified |
failed_verification | unverified (result present, no evidence) |
not_available (no result).

Rules enforced here (from the project brief):
- Agents the user explicitly requires MUST be included; if a required
  agent is blocked or has no usable adapter, the plan is marked blocked
  with the reason — the coordinator never silently substitutes it.
- Blocked agents (official product limits / terms) are never selected
  automatically and are never dispatched through workarounds.
- Selection matches the `submit` capability and agent health, and only
  considers agents whose adapter_type can actually run (manual_handoff
  is a legitimate T0 path and is selectable when explicitly required or
  when nothing else fits, and is labelled as manual in the plan).
"""
from sqlalchemy.orm import Session
from .models import Agent, AgentCapability, Task
from .tasks import TaskService

import re as _re

# Strict verification-evidence grammar (R1.1 final fix 2):
#   reference := ("passed" | "failed") ":" method
#   method    := [a-z0-9] [a-z0-9._-]{0,63}      (non-empty, lowercase)
# Anything else — "passed-malformed", "passedAnything", "passed:",
# "passed:UPPER", a non-string reference — is NOT verification
# evidence and leaves the result "unverified".
_VERIFICATION_RE = _re.compile(r"^(passed|failed):([a-z0-9][a-z0-9._-]{0,63})$")

def verification_state(result) -> str:
    """Derive a result's verification state from explicit evidence only."""
    if not result or not isinstance(result, dict):
        return "not_available"
    for item in result.get("evidence") or []:
        if isinstance(item, dict) and item.get("kind") == "verification":
            ref = item.get("reference")
            if isinstance(ref, str):
                m = _VERIFICATION_RE.fullmatch(ref)
                if m:
                    return "verified" if m.group(1) == "passed" else "failed_verification"
    return "unverified"

# Agents recorded as blocked by official product limits / terms. The
# reason strings are evidence summaries; see docs/agent-capability-matrix.md.
BLOCKED_AGENTS: dict[str, str] = {
    "today": "No official third-party API/MCP server/webhook exists for Today (domestic edition); only manual handoff is possible.",
    "hark": "No public API/MCP/webhook; Hark Pro terms prohibit unauthorized bot/script automation of the service.",
    "xiaodou": "No official API for the Xiaodou app; it is an MCP client only. Manual handoff only.",
}

# Provisional verification dispatch (chicken-and-egg break): an agent in
# status=configured whose submit capability is not yet verified may be
# dispatched ONLY for the exact AMOS verification marker objective below
# and ONLY when explicitly required. Automatic selection never uses it,
# and no other objective shape qualifies. Success is promoted to
# healthy/verified by the verifier's final transition; failure reverts
# to unverified. This never marks submit.verified by itself.
_PROVISIONAL_MARKER_RE = _re.compile(
    r"^\[AMOS-CUE-VERIFY-[0-9a-f]{12}\] Reply with exactly this marker "
    r"and one short sentence confirming you received this task via AMOS\. "
    r"Do not use tools, do not browse, do not create files\.$")

class Coordinator:
    def __init__(self, db: Session, task_service: TaskService | None = None):
        self.db = db
        self.svc = task_service or TaskService(db)

    # ----- planning -----
    MACHINE_OK_STATUSES = {"configured", "healthy"}

    def _agent_facts(self, agent: Agent, objective: str = "") -> dict:
        caps = self.db.query(AgentCapability).filter_by(agent_id=agent.agent_id).all()
        submit = next((c for c in caps if c.name == "submit"), None)
        blocked_reason = BLOCKED_AGENTS.get(agent.agent_id)
        facts = {
            "agent_id": agent.agent_id, "display_name": agent.display_name,
            "adapter_type": agent.adapter_type, "status": agent.status,
            "submit_verified": bool(submit and submit.verified),
            "blocked": blocked_reason is not None,
            "blocked_reason": blocked_reason,
        }
        # Capability/health gate (issue 5): automatic dispatch requires a
        # VERIFIED submit capability and a dispatchable agent status.
        # Manual handoff is a legitimate T0 path but is NOT automatic
        # execution: it is selectable only when explicitly required.
        if facts["blocked"]:
            facts["dispatchable"] = False
            facts["exclusion_reason"] = f"blocked: {blocked_reason}"
        elif agent.status in ("disabled", "revoked"):
            facts["dispatchable"] = False
            facts["exclusion_reason"] = f"agent status is {agent.status}"
        elif agent.adapter_type == "manual_handoff":
            facts["dispatchable"] = False
            facts["exclusion_reason"] = ("manual handoff is human execution, not automatic "
                                         "dispatch; selectable only when explicitly required")
        elif agent.status not in self.MACHINE_OK_STATUSES:
            # status first: leaving healthy clears submit.verified (D
            # invariant), so a degraded agent would otherwise report
            # only "not verified" and hide the real cause
            facts["dispatchable"] = False
            facts["exclusion_reason"] = (f"agent status {agent.status!r} is not dispatchable "
                                         "(requires configured/healthy)"
                                         + ("" if facts["submit_verified"]
                                            else "; submit capability is not verified"))
        elif not facts["submit_verified"]:
            facts["dispatchable"] = False
            facts["exclusion_reason"] = "submit capability is not verified"
        else:
            facts["dispatchable"] = True
            facts["exclusion_reason"] = None
        # Provisional path is separate from dispatchable: auto-selection
        # (which reads dispatchable) can never pick it up.
        facts["provisional_dispatchable"] = bool(
            agent.agent_id == "cue"
            and not facts["blocked"]
            and agent.adapter_type != "manual_handoff"
            and agent.status == "configured"
            and submit is not None and not submit.verified
            and _PROVISIONAL_MARKER_RE.fullmatch(objective or ""))
        return facts

    def plan(self, objective: str, required_agents: list[str] | None = None,
             requester: str = "user") -> dict:
        required = list(required_agents or [])
        facts = {a.agent_id: self._agent_facts(a, objective)
                 for a in self.db.query(Agent).order_by(Agent.agent_id).all()}
        problems: list[str] = []
        selected: list[str] = []
        for rid in required:
            f = facts.get(rid)
            if f is None:
                problems.append(f"required agent {rid!r} is not registered")
            elif f["blocked"]:
                problems.append(f"required agent {rid!r} is blocked: {f['blocked_reason']}")
            elif f["adapter_type"] == "manual_handoff" and f["status"] not in ("disabled", "revoked"):
                selected.append(rid)  # explicitly required human handoff is legitimate
            elif f.get("provisional_dispatchable"):
                selected.append(rid)  # verification marker only; see _PROVISIONAL_MARKER_RE
            elif not f["dispatchable"]:
                problems.append(f"required agent {rid!r} cannot be dispatched: {f['exclusion_reason']}")
            else:
                selected.append(rid)
        if not required:
            # automatic selection: ONLY verified, healthy machine agents.
            auto = [f for f in facts.values() if f["dispatchable"]]
            auto.sort(key=lambda f: f["agent_id"])
            selected = [auto[0]["agent_id"]] if auto else []
            if not selected:
                problems.append("no automatically dispatchable agent: automatic dispatch requires a "
                                "verified submit capability and configured/healthy status; manual "
                                "handoff is never auto-selected")
        excluded = {aid: f["exclusion_reason"] for aid, f in facts.items()
                    if aid not in selected and f["exclusion_reason"]}
        parent = self.svc.create(objective, title=objective[:80], requester=requester,
                                 required_agents=required,
                                 plan={"selected": selected, "problems": problems,
                                       "excluded": excluded,
                                       "agents": {k: facts[k] for k in selected if k in facts}})
        self.svc.transition(parent, "validating")
        self.svc.transition(parent, "planned")
        if problems:
            # planned -> approval_required: a blocked plan needs a human
            # decision; it is never silently re-routed to other agents.
            self.svc.transition(parent, "approval_required", event_type="plan_blocked",
                                detail={"problems": problems})
            return {"parent_task_id": parent.task_id, "status": "blocked",
                    "selected": selected, "problems": problems, "excluded": excluded,
                    "note": "Plan is blocked; required agents were NOT substituted."}
        children = []
        for aid in selected:
            child = self.svc.create(objective, title=f"{objective[:60]} → {aid}",
                                    requester=requester, agent_id=aid, parent_task_id=parent.task_id)
            children.append(child.task_id)
        # Children enter the normal scheduling path (issue 7).
        from .queue import get_queue
        for cid in children:
            try:
                get_queue().enqueue(cid)
                self.svc.note_event(cid, "enqueued", {"via": "coordinator.plan"})
            except Exception as e:  # queue down: DB state is the truth; worker requeues on startup
                self.svc.note_event(cid, "enqueue_failed", {"error": type(e).__name__})
        return {"parent_task_id": parent.task_id, "status": "planned",
                "selected": selected, "children": children, "problems": [], "excluded": excluded}

    # ----- execution -----
    def run(self, parent_task_id: str, owner: str = "coordinator") -> dict:
        parent = self.svc.get(parent_task_id)
        for step in ("queued", "dispatched", "running"):
            if parent.status in ("planned", "approval_required", "queued", "dispatched"):
                try:
                    parent = self.svc.transition(parent, step, event_type="parent_advance")
                except Exception:
                    break
        children = self.svc.children(parent_task_id)
        # Re-entry safe (issue 9): children are never re-created, and the
        # dispatch record makes re-dispatch a no-op. Each child is driven
        # according to its CURRENT state; running children are polled in
        # rounds, never assumed failed.
        ACTIVE = ("draft", "planned", "queued", "dispatched", "running", "verifying")
        for _round in range(3):
            pending = False
            for child in children:
                child = self.svc.get(child.task_id)
                if child.status not in ACTIVE and child.status != "unknown":
                    continue  # terminal or waiting: nothing to drive this round
                token = self.svc.acquire_lease(child.task_id, owner)
                try:
                    if child.status in ("draft", "planned", "queued"):
                        t = self.svc.dispatch(child.task_id, owner, token)
                    else:
                        t = child  # already dispatched (or unknown): verify, never resend
                    if t.status == "verifying":
                        t = self.svc.collect(child.task_id, owner, token)
                    elif t.status in ("running", "dispatched", "unknown"):
                        t = self.svc.poll(child.task_id, owner, token)
                        if t.status == "verifying":
                            t = self.svc.collect(child.task_id, owner, token)
                    if t.status in ACTIVE:
                        pending = True
                finally:
                    self.svc.release_lease(child.task_id, owner, token)
            if not pending:
                break
        results = [{"task_id": c.task_id, "agent_id": c.agent_id, "status": c.status,
                    "result": c.result, "error": c.error}
                   for c in (self.svc.get(ch.task_id) for ch in children)]
        return self.synthesize(parent_task_id, results)

    # ----- synthesis -----
    def synthesize(self, parent_task_id: str, child_results: list[dict] | None = None) -> dict:
        parent = self.svc.get(parent_task_id)
        if child_results is None:
            children = self.svc.children(parent_task_id)
            child_results = [{"task_id": c.task_id, "agent_id": c.agent_id, "status": c.status,
                              "result": c.result, "error": c.error} for c in children]
        statuses = [c["status"] for c in child_results]
        ACTIVE = ("draft", "planned", "queued", "dispatched", "running", "verifying", "approval_required")
        if child_results and all(s == "succeeded" for s in statuses):
            agg = "succeeded"
        elif any(s in ACTIVE for s in statuses):
            agg = "running"  # still in flight: NEVER aggregated as failed
        elif any(s == "succeeded" for s in statuses):
            agg = "partial"
        elif any(s in ("waiting_user", "waiting_external") for s in statuses):
            agg = "waiting_user"
        elif any(s == "unknown" for s in statuses):
            agg = "unknown"
        elif child_results:
            agg = "failed"
        else:
            agg = parent.status
        provenance = []
        for c in child_results:
            vstate = verification_state(c.get("result"))
            provenance.append({
                "task_id": c["task_id"], "agent_id": c["agent_id"],
                "verification_state": vstate,
                # Compatibility field, derivation CORRECTED in R1.1 (it
                # previously meant "a result exists"): now true ONLY
                # when explicit verification evidence exists. The exact
                # state is in verification_state.
                "verified_result": vstate == "verified",
            })
        v_counts: dict[str, int] = {}
        for pr in provenance:
            v_counts[pr["verification_state"]] = v_counts.get(pr["verification_state"], 0) + 1
        synthesis = {
            "objective": parent.objective,
            "aggregate_status": agg,
            "children": child_results,
            "provenance": provenance,
            "verification": {
                "states": {pr["task_id"]: pr["verification_state"] for pr in provenance},
                "summary": v_counts,
                # The parent is "verified" ONLY if every child is.
                "all_verified": bool(provenance) and all(
                    pr["verification_state"] == "verified" for pr in provenance),
            },
            "note": "Synthesis preserves each child's own status, result and "
                    "verification state; unverified or unknown child outcomes "
                    "are never upgraded.",
        }
        if agg in ("succeeded", "partial", "failed", "unknown", "waiting_user", "running") and parent.status != agg:
            try:
                self.svc.transition(parent, agg, event_type="synthesis", detail={"synthesis": synthesis})
            except Exception:
                # walk the legal path planned->queued->dispatched->running->agg
                try:
                    for step in ("queued", "dispatched", "running"):
                        parent = self.svc.get(parent_task_id)
                        if parent.status == agg:
                            break
                        try:
                            parent = self.svc.transition(parent, step, event_type="parent_advance")
                        except Exception:
                            break
                    parent = self.svc.get(parent_task_id)
                    if parent.status != agg:
                        self.svc.transition(parent, agg, event_type="synthesis", detail={"synthesis": synthesis})
                except Exception:
                    parent = self.svc.get(parent_task_id)
                    synthesis["parent_status"] = parent.status
        parent = self.svc.get(parent_task_id)
        if parent.result != synthesis:
            parent.result = synthesis
            self.db.commit()
        return {"parent_task_id": parent_task_id, "status": agg, "synthesis": synthesis}
