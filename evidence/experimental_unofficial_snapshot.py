"""Experimental unofficial adapters for Hark / Xiaodou (self-developed lane).

Authorized 2026-12-12: user approved self-development with a disposable
secondary account ("small account") login step performed by the user.
Main accounts must never be used here.

Basis: DIEHAO_AUDIT_REPORT.md protocol intelligence (endpoint shapes
only; no third-party code copied):
- Hark REST: /api/conversations/main, /api/sync/poll,
  /api/messages/send, /api/billing/summary.
- Xiaodou: Android-client style chat/completion streaming endpoint.

Hard boundaries:
- NOT wired into coordinator/registry/production. Importing this module
  changes no dispatch behavior; BLOCKED_AGENTS remains authoritative
  until a separate reviewed decision.
- No session material in code/config/chat: config carries only
  `session_env` (env var NAME) or `session_file` (path, must be 0600).
  Values are resolved at request time, never logged or returned.
- Single pinned disposable account: config must declare
  account_kind="disposable" and a non-empty account_label; primary /
  main accounts are rejected at construction.
- Transport is injected. With no transport or no session the adapter
  fails closed (provably nothing sent) — it never fakes success.
- Submit is never auto-retried: transport failure / 5xx after the
  request may have left = outcome_unknown; recovery is read-only poll.
- Succeeded requires evidence: a terminal provider state plus an
  assistant reply attributable to this submission (marker match for
  verification tasks). Anything else maps to running/unknown.
"""
import os
import re
import secrets
import stat
import threading

from .base import AdapterHealth, BaseAdapter, SubmitResult, UnsupportedCapability

MARKER_RE = re.compile(r"^\[AMOS-(HARK|XIAODOU)-VERIFY-([0-9a-f]{12})\] Reply with exactly this marker and nothing else\.$")


def build_marker_objective(agent_id: str) -> str:
    tag = {"hark": "HARK", "xiaodou": "XIAODOU"}[agent_id]
    return f"[AMOS-{tag}-VERIFY-{secrets.token_hex(6)}] Reply with exactly this marker and nothing else."


def marker_of(objective: str) -> str | None:
    m = MARKER_RE.match(objective or "")
    return objective.split("]")[0] + "]" if m else None


class ExperimentalConfigError(Exception):
    pass


class _ExperimentalBase(BaseAdapter):
    provider = "experimental"
    send_path = ""
    poll_path = ""
    health_path = ""

    def __init__(self, agent_id, config=None, transport=None):
        super().__init__(agent_id, config)
        if self.config.get("account_kind") != "disposable":
            raise ExperimentalConfigError(
                "experimental lane requires account_kind='disposable' (small account only; main accounts forbidden)")
        if not str(self.config.get("account_label") or "").strip():
            raise ExperimentalConfigError("account_label (non-credential label) is required for pinning")
        if self.config.get("session_env") and self.config.get("session_file"):
            raise ExperimentalConfigError("configure exactly one of session_env / session_file")
        self._transport = transport
        self._ledger: dict[str, dict] = {}  # task_id -> submission record
        self._submit_lock = threading.Lock()  # concurrent duplicate submit cannot double-send

    # -- session -----------------------------------------------------
    def _session_value(self) -> str | None:
        env = self.config.get("session_env")
        if env:
            return os.environ.get(env) or None
        path = self.config.get("session_file")
        if path:
            try:
                mode = stat.S_IMODE(os.stat(path).st_mode)
            except OSError:
                return None
            if mode != 0o600:
                raise ExperimentalConfigError("session_file must be exactly 0600")
            with open(path, encoding="utf-8") as fh:
                return fh.read().strip() or None
        return None

    def _ready(self) -> str | None:
        """Return a fail-closed reason, or None when ready to send."""
        if self._transport is None:
            return "transport_not_configured"
        if not self._session_value():
            return "awaiting_user_login"  # user logs in the small account
        return None

    def _call(self, method, path, payload=None):
        headers = {"Authorization": f"Bearer {self._session_value()}"}
        return self._transport(method, path, payload, headers)

    # -- SDK ---------------------------------------------------------
    def discover_capabilities(self):
        return [{"name": n, "support": "experimental_unofficial", "verified": False}
                for n in ("submit", "status", "result")] + \
               [{"name": n, "support": "unsupported", "verified": False}
                for n in ("cancel", "continue", "stream", "webhook")]

    def health_check(self):
        reason = self._ready()
        if reason:
            return AdapterHealth("unknown", reason)
        try:
            status, _ = self._call("GET", self.health_path)
        except Exception:
            return AdapterHealth("unknown", "transport_error")
        if status == 200:
            return AdapterHealth("healthy", "experimental_unofficial")
        if status in (401, 403):
            return AdapterHealth("unhealthy", "auth_rejected_relogin_small_account")
        return AdapterHealth("degraded", f"http_{status}")

    def submit(self, task):
        with self._submit_lock:
            return self._submit_locked(task)

    def _submit_locked(self, task):
        task_id = str(task.get("task_id") or "")
        objective = str(task.get("objective") or "").strip()
        if not task_id or not objective:
            return SubmitResult("", "failed", {"reason": "invalid_task"})
        prior = self._ledger.get(task_id)
        if prior:  # idempotent: never resend the same task
            return SubmitResult(prior["provider_ref"], prior["status"],
                                {"reason": "duplicate_submit_suppressed"})
        reason = self._ready()
        if reason:  # provably nothing sent
            return SubmitResult("", "failed", {"reason": reason})
        try:
            status, body = self._call("POST", self.send_path,
                                      {"message": objective, "client_task_id": task_id})
        except Exception:
            rec = {"provider_ref": f"{self.provider}:unknown:{task_id}",
                   "status": "outcome_unknown", "objective": objective, "task_id": task_id}
            self._ledger[task_id] = rec
            return SubmitResult(rec["provider_ref"], "outcome_unknown",
                                {"reason": "transport_failure_may_have_sent"})
        body = body if isinstance(body, dict) else {}
        if status in (401, 403):
            return SubmitResult("", "failed", {"reason": "auth_rejected"})
        if status == 429:
            return SubmitResult("", "failed", {"reason": "rate_limited_no_retry"})
        if status >= 500:
            rec = {"provider_ref": f"{self.provider}:unknown:{task_id}",
                   "status": "outcome_unknown", "objective": objective, "task_id": task_id}
            self._ledger[task_id] = rec
            return SubmitResult(rec["provider_ref"], "outcome_unknown",
                                {"reason": f"http_{status}_may_have_sent"})
        if status not in (200, 201, 202):
            return SubmitResult("", "failed", {"reason": f"http_{status}"})
        ref = str(body.get("id") or body.get("message_id") or body.get("conversation_id") or "")
        if not ref:
            rec = {"provider_ref": f"{self.provider}:unknown:{task_id}",
                   "status": "outcome_unknown", "objective": objective, "task_id": task_id}
            self._ledger[task_id] = rec
            return SubmitResult(rec["provider_ref"], "outcome_unknown",
                                {"reason": "accepted_without_ref"})
        provider_ref = f"{self.provider}:{ref}"
        if any(r["provider_ref"] == provider_ref for r in self._ledger.values()):
            rec = {"provider_ref": f"{self.provider}:conflict:{task_id}",
                   "status": "outcome_unknown", "objective": objective,
                   "task_id": task_id}
            self._ledger[task_id] = rec
            return SubmitResult(rec["provider_ref"], "outcome_unknown",
                                {"reason": "provider_ref_conflict"})
        rec = {"provider_ref": provider_ref, "status": "running",
               "objective": objective, "task_id": task_id}
        self._ledger[task_id] = rec
        return SubmitResult(rec["provider_ref"], "running",
                            {"experimental_unofficial": True})

    def _poll(self, provider_ref):
        matches = [r for r in self._ledger.values()
                   if r["provider_ref"] == provider_ref]
        rec = matches[0] if len(matches) == 1 else None
        if rec is None:  # unknown/wrong/ambiguous ref: fail closed, no request
            return {"status": "unknown", "reason": "unknown_provider_ref",
                    "provider_ref": provider_ref}
        reason = self._ready()
        if reason:
            return {"status": "unknown", "reason": reason, "provider_ref": provider_ref}
        from urllib.parse import quote
        try:
            status, body = self._call(
                "GET", f"{self.poll_path}?ref={quote(provider_ref, safe='')}"
                       f"&task_id={quote(rec.get('task_id',''), safe='')}")
        except Exception:
            return {"status": "unknown", "reason": "transport_error",
                    "provider_ref": provider_ref}
        if status != 200 or not isinstance(body, dict):
            return {"status": "unknown", "reason": f"http_{status}",
                    "provider_ref": provider_ref}
        return body

    def _evaluate(self, provider_ref, body):
        """Conservative mapping; succeeded needs terminal + reply evidence."""
        matches = [r for r in self._ledger.values()
                   if r["provider_ref"] == provider_ref]
        rec = matches[0] if len(matches) == 1 else None
        if rec is None:
            return {"status": "unknown", "provider_ref": provider_ref,
                    "reason": "unknown_provider_ref"}
        marker = marker_of(rec["objective"])
        messages = body.get("messages") if isinstance(body.get("messages"), list) else []
        replies = [str(m.get("content") or "") for m in messages
                   if isinstance(m, dict) and m.get("role") == "assistant"]
        terminal = body.get("state") in ("completed", "stopped", "done")
        # identity fields, when provided, must ALL agree on EVERY path
        for field, want in (("provider_ref", provider_ref),
                            ("task_id", rec.get("task_id"))):
            if body.get(field) is not None and body.get(field) != want:
                return {"status": "unknown", "provider_ref": provider_ref,
                        "reason": "identity_conflict"}
        if marker:
            hit = any(isinstance(m, dict) and m.get("role") == "assistant"
                      and str(m.get("content") or "").strip() == marker
                      and not any(m.get(f) is not None and m.get(f) != w
                                  for f, w in (("provider_ref", provider_ref),
                                               ("task_id", rec.get("task_id"))))
                      for m in messages)
            if hit and terminal:
                return {"status": "succeeded", "provider_ref": provider_ref,
                        "result": marker, "evidence": "marker_exact_match"}
            if hit and not terminal:
                return {"status": "running", "provider_ref": provider_ref,
                        "reason": "marker_seen_not_terminal"}
            return {"status": "running" if not terminal else "unknown",
                    "provider_ref": provider_ref, "reason": "marker_not_seen"}
        if terminal and replies:
            body_attributed = (body.get("provider_ref") == provider_ref
                               or body.get("task_id") == rec.get("task_id"))
            selected = []
            for m in messages:
                if not (isinstance(m, dict) and m.get("role") == "assistant"):
                    continue
                conflict = any(m.get(f) is not None and m.get(f) != w
                               for f, w in (("provider_ref", provider_ref),
                                            ("task_id", rec.get("task_id"))))
                if conflict:
                    continue  # other task's message: never selected
                if (m.get("provider_ref") == provider_ref
                        or m.get("task_id") == rec.get("task_id")
                        or (body_attributed and m.get("provider_ref") is None
                            and m.get("task_id") is None)):
                    selected.append(str(m.get("content") or ""))
            if not selected:
                return {"status": "unknown", "provider_ref": provider_ref,
                        "reason": "unattributable_reply"}
            return {"status": "succeeded", "provider_ref": provider_ref,
                    "result": selected[-1],
                    "evidence": "terminal_plus_attributable_reply"}
        if terminal:
            return {"status": "unknown", "provider_ref": provider_ref,
                    "reason": "terminal_without_reply"}
        return {"status": "running", "provider_ref": provider_ref}

    def get_status(self, provider_ref):
        body = self._poll(provider_ref)
        if body.get("status") == "unknown" and "messages" not in body:
            return body
        out = self._evaluate(provider_ref, body)
        return {k: v for k, v in out.items() if k != "result"}

    def collect_result(self, provider_ref):
        body = self._poll(provider_ref)
        if body.get("status") == "unknown" and "messages" not in body:
            return body
        return self._evaluate(provider_ref, body)

    def cancel(self, provider_ref):
        raise UnsupportedCapability("cancel")


class HarkExperimentalAdapter(_ExperimentalBase):
    adapter_type = "hark_experimental_unofficial"
    provider = "hark"
    send_path = "/api/messages/send"
    poll_path = "/api/sync/poll"
    health_path = "/api/conversations/main"


class XiaodouExperimentalAdapter(_ExperimentalBase):
    adapter_type = "xiaodou_experimental_unofficial"
    provider = "xiaodou"
    send_path = "/chat/completion"
    poll_path = "/chat/completion/poll"
    health_path = "/chat/completion/health"
