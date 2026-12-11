"""Manus / Cue REST Adapter — AMOS's machine interface to Cue Agents.

Implements the Adapter SDK (app/adapters/base.py) over the Manus API v2
(https://api.manus.ai/v2/), the official channel that reaches Agents
created in the Cue app (verified live at connector level on 2026-12-10;
see AMOS_M2-1D-A_CUE_ACCEPTANCE.md). This adapter was built and tested
entirely against mock HTTP transports — no real API call has been made
through it, and the registry entry for cue is NOT marked verified by
this code.

Design rules (M2-1D-B):
- The adapter only ever talks to ONE pre-bound Cue Agent: config must
  carry `agent_task_id`, the Agent's main task id, obtained beforehand
  from agent.list / agent.detail and bound by an operator. A task dict
  can never steer dispatch to an arbitrary Manus task id.
- Credentials: config carries `secret_ref` only (validated by
  app/secret_ref.py). `env:NAME` is resolved from this process's
  environment at request time. `vault://` has NO resolver in AMOS and
  is rejected with an explicit error — support is not faked. Muse's
  connector credential proxy is a different runtime and is not used.
- The API key is placed in the `x-manus-api-key` header at request time
  only. It is never logged, never put in a URL, and never included in
  error messages. Redirects are never followed.
- Status mapping is conservative (docs/manus-cue-status-mapping.md):
  Manus `stopped` is NOT automatically cancelled or succeeded; waiting
  states surface as waiting_user with their kind preserved; anything
  unrecognized maps to unknown with the raw status preserved.
  "succeeded" requires completion EVIDENCE: the agent's own lifecycle
  event closing the turn (a status_update with agent_status=stopped
  that is the newest event of this turn's window) plus evidence the
  turn actually ran. An assistant_message alone, a brief text, or the
  task-level stopped state are NOT completion evidence; without it the
  status is unknown and any reply found is preserved, not claimed.
- No automatic retry of task.sendMessage: a timeout / connection drop
  on submit returns SubmitResult(status="outcome_unknown") because the
  message may or may not have been delivered. Recovery is by re-reading
  task.detail / task.listMessages, never by blind resend. Turn context
  (submission intent, AMOS task id, timestamp, delivery outcome) is
  kept in a turn store — DB-backed in production, so attribution
  survives adapter rebuilds and process restarts. Dispatch-level
  idempotency is enforced by the TaskService dispatch record, not by
  this adapter.
- Response filtering: message attachments are reduced to filename +
  content type (signed URLs dropped); artifact URLs are stripped of
  their query string (signature) everywhere they are returned; Agent
  persona text (`about`) is never returned by discover_agents().
"""
import os, time
from datetime import datetime, timezone
from urllib.parse import urlparse, urlunparse
import httpx
from .base import BaseAdapter, ConversationBusyError, AdapterHealth, SubmitResult, UnsupportedCapability
from ..secret_ref import validate_secret_ref
from ..validation import validate_result_envelope

DEFAULT_BASE_URL = "https://api.manus.ai"
MAX_MESSAGE_PAGES = 5
# Exact-match whitelist for task.sendMessage delivery states (R1: no
# substring matching — an unrecognized business status is outcome_unknown).
DELIVERED_STATES = {"delivered"}
WAITING_DELIVERY_STATES = {"pending", "held", "waiting", "awaiting_confirmation", "approval_required"}

def _event_ts(ev) -> int | None:
    """Validated event timestamp (ms). Missing/unparseable -> None; such
    events are excluded from completion attribution (conservative)."""
    try:
        return int(ev.get("timestamp"))
    except (TypeError, ValueError):
        return None

def _sort_events(events: list[dict]) -> list[dict]:
    """Newest first by validated timestamp — never trust API return order.
    Events without a usable timestamp sort last."""
    return sorted(events, key=lambda e: (_event_ts(e) is None, -(_event_ts(e) or 0)))

class ManusError(Exception):
    """Base for adapter errors. Messages never contain credentials or
    request payloads."""

class ManusConfigError(ManusError):
    """Missing/invalid configuration or unresolvable secret_ref."""

class ManusAuthError(ManusError):
    """The API rejected the credential (HTTP 401/403)."""

class ManusRateLimitError(ManusError):
    def __init__(self, retry_after: str | None = None):
        self.retry_after = retry_after
        super().__init__("rate limited by Manus API (HTTP 429); no automatic retry was attempted")

class ManusAPIError(ManusError):
    def __init__(self, message: str, http_status: int | None = None, error_code: str | None = None):
        self.http_status = http_status
        self.error_code = error_code
        super().__init__(message)

class ManusTransportError(ManusError):
    """Timeout / connection failure. For reads this is safe to retry by
    the caller; for submit the adapter converts it to outcome_unknown."""

def _strip_signed_url(url):
    """Drop query string and fragment (signature material) from a URL,
    keeping scheme/host/path so the artifact stays identifiable."""
    if not isinstance(url, str) or not url:
        return None
    p = urlparse(url)
    return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))

def _ms_to_iso(ms) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")

_PLACEHOLDER_VALUES = {
    "change_me", "changeme", "change-me", "placeholder", "your-api-key",
    "your_api_key", "your-manus-api-key", "example", "sample", "todo",
    "replace-me", "insert-api-key", "api-key", "none", "null",
    "manus_api_key",
}

def _looks_like_placeholder(value: str) -> bool:
    v = value.strip().lower()
    if v in _PLACEHOLDER_VALUES:
        return True
    if len(v) >= 3 and set(v) <= {"x", "*"}:
        return True
    return v.startswith("your-") and v.endswith("-here")

class ManusCueAdapter(BaseAdapter):
    adapter_type = "rest"

    def __init__(self, agent_id: str = "cue", config: dict | None = None, transport=None, turn_store=None,
                 amos_task_id: str | None = None):
        super().__init__(agent_id, config)
        # R2 turn isolation: the AMOS task this adapter instance serves.
        # TaskService passes it per call; submit() also adopts it from
        # the task dict. All turn reads/writes are scoped to it.
        self._amos_task_id = amos_task_id
        self._turn_id: str | None = None
        self._transport = transport  # httpx transport for tests; None = real network
        self._client: httpx.Client | None = None
        self._revoked = False  # local authorization detached by revoke()
        # Turn context lives in a turn store: DB-backed in production
        # (survives instance rebuilds and process restarts), in-memory
        # only for single-process tests. The intent (with its timestamp)
        # is recorded BEFORE the external request is sent.
        from ..turn_store import MemoryTurnStore
        self._turn_store = turn_store or MemoryTurnStore()

    @property
    def _turns(self) -> dict:
        """Compatibility view for the in-memory store (tests): the
        latest turn per provider_ref, as the pre-R2 layout exposed."""
        inner = getattr(self._turn_store, "_turns", None)
        if inner is None:
            return {}
        out: dict[str, dict] = {}
        for turn in inner.values():
            cur = out.get(turn["provider_ref"])
            if cur is None or turn["submitted_ms"] >= cur["submitted_ms"]:
                out[turn["provider_ref"]] = turn
        return out

    def _latest_turn(self, provider_ref: str) -> dict:
        """THIS task's latest turn — never the shared conversation's
        global latest (R2 isolation)."""
        return self._turn_store.latest(provider_ref, self._amos_task_id) or {}

    def _release_conversation_lock(self, provider_ref: str) -> None:
        turn = self._latest_turn(provider_ref)
        turn_id = self._turn_id or turn.get("turn_id")
        if turn_id:
            self._turn_store.release_conversation_lock(self.agent_id, turn_id)

    # ----- configuration & credential resolution -----

    @property
    def _base_url(self) -> str:
        return str(self.config.get("base_url") or DEFAULT_BASE_URL).rstrip("/")

    @property
    def bound_task_id(self) -> str | None:
        v = self.config.get("agent_task_id")
        return v if isinstance(v, str) and v else None

    def _resolve_api_key(self) -> str:
        if self._revoked:
            raise ManusConfigError(
                "this adapter's local authorization was revoked; call authorize() to re-establish it")
        ref = self.config.get("secret_ref")
        if ref is None:
            raise ManusConfigError("secret_ref is not configured for this adapter")
        validate_secret_ref(ref)  # raises ValueError with a value-free message
        if ref.startswith("env:"):
            value = os.environ.get(ref[4:])
            if not value:
                raise ManusConfigError(
                    "credential environment variable named by secret_ref is not set in this process")
            if _looks_like_placeholder(value):
                # e.g. an operator copied .env.example without replacing
                # the placeholder: that is NOT a credential and must
                # never be sent to the API as one (M2-1D-E).
                raise ManusConfigError(
                    "credential environment variable holds a placeholder value, not a credential")
            return value
        # vault:// — AMOS has no vault resolver; refuse honestly.
        raise ManusConfigError("vault:// secret_ref resolution is not implemented in AMOS")

    def _http(self) -> httpx.Client:
        if self._client is None:
            timeout = float(self.config.get("timeout_seconds", 30))
            self._client = httpx.Client(base_url=self._base_url, timeout=timeout,
                                        follow_redirects=False, transport=self._transport)
        return self._client

    # ----- low-level request -----

    def _request(self, endpoint: str, http: str = "GET", params: dict | None = None,
                 body: dict | None = None) -> dict:
        key = self._resolve_api_key()
        try:
            resp = self._http().request(http, f"/v2/{endpoint}", params=params, json=body,
                                        headers={"x-manus-api-key": key})
        except httpx.TimeoutException:
            raise ManusTransportError(f"request to {endpoint} timed out")
        except httpx.HTTPError:
            raise ManusTransportError(f"connection to Manus API failed for {endpoint}")
        if resp.status_code in (401, 403):
            code = msg = None
            try:
                _payload = resp.json()
            except ValueError:
                _payload = None
            if isinstance(_payload, dict):
                _err = _payload.get("error")
                if isinstance(_err, dict):
                    code, msg = _err.get("code"), _err.get("message")
                if code is None:
                    code = _payload.get("code")
                if msg is None:
                    msg = _payload.get("message")
            detail = ""
            if code is not None or msg is not None:
                detail = (f", code={str(code)[:64]}: {str(msg)[:200]}"
                          .replace("\n", " ").replace("\r", " "))
            raise ManusAuthError(
                f"Manus API rejected the credential (HTTP {resp.status_code}{detail})")
        if resp.status_code == 429:
            raise ManusRateLimitError(retry_after=resp.headers.get("Retry-After"))
        try:
            payload = resp.json()
        except ValueError:
            raise ManusAPIError(f"Manus API returned a non-JSON response (HTTP {resp.status_code})",
                                http_status=resp.status_code)
        err = payload.get("error") if isinstance(payload, dict) else None
        if resp.status_code >= 400 or (isinstance(payload, dict) and payload.get("ok") is False):
            code = (err or {}).get("code") if isinstance(err, dict) else None
            msg = (err or {}).get("message") if isinstance(err, dict) else None
            raise ManusAPIError(
                f"Manus API error (HTTP {resp.status_code}, code={code}): {str(msg)[:200]}",
                http_status=resp.status_code, error_code=code)
        if not isinstance(payload, dict):
            raise ManusAPIError("Manus API returned an unexpected response shape",
                                http_status=resp.status_code)
        return payload

    # ----- discovery -----

    def discover_capabilities(self) -> list[dict]:
        return [{"name": "submit", "direction": "inbound_to_agent", "verified": False,
                 "supports_status": True, "supports_result": True, "supports_cancel": True,
                 "supports_stream": False, "supports_webhook": False,
                 "notes": "Manus API v2 REST adapter for Cue Agents. Live-verified at "
                          "connector level on 2026-12-10 (M2-1D-A); registry verification "
                          "pending independent review."}]

    def discover_agents(self) -> list[dict]:
        """List the account's custom Agents (agent.list), filtered to
        identity fields only — persona text (`about`) is never returned."""
        payload = self._request("agent.list")
        out = []
        for a in payload.get("data") or []:
            out.append({"agent_task_id": a.get("task_id") or a.get("id"),
                        "nickname": a.get("nickname"), "email": a.get("email")})
        return out

    def check_binding(self) -> dict:
        """Confirm the bound agent_task_id is visible in this account."""
        bound = self.bound_task_id
        if not bound:
            return {"bound": False, "note": "agent_task_id is not configured"}
        ids = {a["agent_task_id"] for a in self.discover_agents()}
        return {"bound": bound in ids, "agent_task_id": bound,
                "note": "bound agent visible in account" if bound in ids
                        else "bound agent NOT visible in this account (wrong account or deleted agent)"}

    # ----- authorization lifecycle -----

    def authorize(self, scopes: list[str] | None = None) -> dict:
        # Resolve first (raises ManusConfigError on missing/unresolvable
        # reference), then prove the key against the account. A locally
        # revoked adapter may re-authorize; a failed attempt restores the
        # revoked flag.
        was_revoked = self._revoked
        self._revoked = False
        try:
            self._resolve_api_key()
            me = self._request("user.me")
        except Exception:
            self._revoked = was_revoked
            raise
        self._authorized = True
        return {"status": "authorized", "agent_id": self.agent_id,
                "account_email": me.get("email"), "account_name": me.get("name"),
                "scopes": scopes or [],
                "note": "API key verified against the Manus account. The key itself is "
                        "held only via secret_ref and never stored by AMOS."}

    def revoke(self) -> dict:
        """Detach THIS adapter's local authorization. This does NOT revoke
        the Manus API key itself: the key remains valid server-side until
        it is deleted in Manus settings. The result says so explicitly so
        no caller can mistake a local detach for a remote revocation.
        After revoke(), every request path refuses to resolve the
        credential (health_check reports unknown) until authorize()
        succeeds again."""
        self._authorized = False
        self._revoked = True
        return {"status": "revoked_local", "agent_id": self.agent_id,
                "remote_credential_revoked": False,
                "note": "Local authorization detached: this adapter will no longer use the "
                        "credential reference. The Manus API key itself is NOT revoked — "
                        "it stays valid until deleted in Manus settings."}

    def health_check(self) -> AdapterHealth:
        try:
            self._resolve_api_key()
        except ManusError as e:
            return AdapterHealth(status="unknown", detail=str(e))
        try:
            self._request("user.me")
        except ManusAuthError as e:
            return AdapterHealth(status="unhealthy", detail=str(e))
        except ManusError as e:
            return AdapterHealth(status="degraded", detail=str(e))
        detail = "Manus API reachable; credential accepted."
        try:
            credits = self._request("usage.availableCredits")
            if isinstance(credits.get("total_credits"), (int, float)):
                detail += f" Credits available: {credits['total_credits']}."
        except ManusError:
            pass  # credits are informational; account reachability already proven
        return AdapterHealth(status="healthy", detail=detail)

    # ----- task lifecycle -----

    def _require_binding(self, provider_ref: str | None = None) -> str:
        bound = self.bound_task_id
        if not bound:
            raise ManusConfigError("agent_task_id is not configured; this adapter is not bound to a Cue Agent")
        if provider_ref is not None and provider_ref != bound:
            raise ManusAPIError(
                "provider_ref does not match this adapter's bound Cue Agent; refusing to act on an arbitrary Manus task")
        return bound

    def submit(self, task: dict) -> SubmitResult:
        bound = self._require_binding()
        objective = task.get("objective")
        if not isinstance(objective, str) or not objective.strip():
            raise ManusConfigError("task.objective (message content) is required")
        # Record the submission INTENT (with its timestamp) BEFORE the
        # request is sent, so events generated while the request is in
        # flight are attributable to this turn, and a timeout still
        # leaves a recoverable turn record.
        if task.get("task_id"):
            self._amos_task_id = task["task_id"]
        submitted_ms = int(time.time() * 1000)
        turn = self._turn_store.record_intent(self.agent_id, bound, task.get("task_id"), submitted_ms)
        previous_turn_id, self._turn_id = self._turn_id, turn["turn_id"]
        # R2 serialization: the remote side is ONE shared conversation.
        # If another AMOS task's turn is active on this agent, do NOT
        # send — the submission provably has not started, so the caller
        # can safely retry later (ConversationBusyError, not unknown).
        if not self._turn_store.acquire_conversation_lock(self.agent_id, self._turn_id,
                                                          task.get("task_id"),
                                                          previous_turn_id=previous_turn_id):
            self._turn_store.mark(bound, "deferred",
                                  {"reason": "conversation_busy"},
                                  turn_id=self._turn_id)
            holder = self._turn_store.conversation_lock_holder(self.agent_id) or {}
            raise ConversationBusyError(
                f"agent {self.agent_id} conversation is busy with turn "
                f"{holder.get('turn_id')} (amos task {holder.get('amos_task_id')}); "
                "submission not started, safe to retry later")
        try:
            resp = self._request("task.sendMessage", http="POST",
                                 body={"task_id": bound, "message": {"content": objective}})
        except ManusTransportError:
            # The message may or may not have arrived. Never auto-resend:
            # report outcome_unknown and let the caller verify via
            # task.detail / task.listMessages.
            self._turn_store.mark(bound, "outcome_unknown", {"reason": "transport_failure"}, turn_id=self._turn_id)
            return SubmitResult(provider_ref=bound, status="outcome_unknown",
                                detail={"note": "Delivery outcome unknown (transport failure). "
                                                "Verify via get_status/collect_result before any resend.",
                                        "manus_task_id": bound})
        except ManusAPIError as e:
            if e.http_status is not None and e.http_status >= 500:
                self._turn_store.mark(bound, "outcome_unknown", {"reason": "http_5xx", "http_status": e.http_status}, turn_id=self._turn_id)
                return SubmitResult(provider_ref=bound, status="outcome_unknown",
                                    detail={"note": "Manus returned a server error; delivery outcome unknown. "
                                                    "Verify before any resend.",
                                            "manus_task_id": bound, "http_status": e.http_status})
            self._turn_store.mark(bound, "failed", {"reason": "rejected", "http_status": e.http_status}, turn_id=self._turn_id)
            raise
        delivery = resp.get("status")
        if delivery in DELIVERED_STATES:
            status = "running"
            self._turn_store.mark(bound, "delivered", {"request_id": resp.get("request_id")}, turn_id=self._turn_id)
        elif delivery in WAITING_DELIVERY_STATES:
            status = "waiting_user"
            self._turn_store.mark(bound, "waiting_user", {"request_id": resp.get("request_id")}, turn_id=self._turn_id)
        else:
            status = "outcome_unknown"
            self._turn_store.mark(bound, "outcome_unknown",
                                  {"reason": "unrecognized_delivery_status", "manus_delivery_status": delivery},
                                  turn_id=self._turn_id)
        return SubmitResult(provider_ref=bound, status=status,
                            detail={"manus_delivery_status": delivery, "manus_task_id": bound,
                                    "request_id": resp.get("request_id")})

    def _fetch_messages(self, task_id: str, max_pages: int = 1) -> list[dict]:
        """Newest-first message events, following next_cursor up to
        max_pages. Returns raw event dicts; filtering happens in callers."""
        events: list[dict] = []
        cursor = None
        for _ in range(max_pages):
            params = {"task_id": task_id}
            if cursor:
                params["cursor"] = cursor
            payload = self._request("task.listMessages", params=params)
            events.extend(payload.get("messages") or [])
            cursor = payload.get("next_cursor")
            if not cursor:
                break
        return _sort_events(events)

    @staticmethod
    def _waiting_kind(events: list[dict]) -> tuple[str | None, str | None]:
        """Inspect the newest status_update for a waiting state.
        Returns (waiting_kind, waiting_for_event_id)."""
        for ev in events:
            if ev.get("type") != "status_update":
                continue
            su = ev.get("status_update") or {}
            if su.get("agent_status") != "waiting":
                return None, None
            detail = su.get("status_detail") or {}
            etype = str(detail.get("waiting_for_event_type") or "")
            event_id = detail.get("waiting_for_event_id")
            if "AskUser" in etype:
                return "ask", event_id
            if "confirm" in etype.lower() or detail.get("confirm_input_schema"):
                return "confirm_action", event_id
            return "unknown_waiting", event_id
        return None, None

    def _classify(self, task_obj: dict, events: list[dict], provider_ref: str) -> dict:
        raw = task_obj.get("status")
        out = {"provider_ref": provider_ref, "manus_status": raw,
               "manus_task_title": task_obj.get("title")}
        if raw == "running":
            out["status"] = "running"
            return out
        if raw == "error":
            out["status"] = "failed"
            out["stop_reason"] = "manus_error"
            return out
        if raw == "deleted":
            out["status"] = "unknown"
            out["stop_reason"] = "deleted"
            out["note"] = "Manus reports the task as deleted; not treated as cancelled or failed."
            return out
        if raw == "waiting":
            kind, event_id = self._waiting_kind(events)
            out["status"] = "waiting_user"
            out["waiting_kind"] = kind or "unknown_waiting"
            if event_id:
                out["waiting_for_event_id"] = event_id
            return out
        if raw == "stopped":
            # Stale-stop guard: right after submit, the provider status
            # can still read "stopped" from the PREVIOUS turn while this
            # turn's window contains only the user_message we just sent
            # (no lifecycle/reply event yet). That is a pending turn, not
            # an unclassified stop — reporting unknown here strands the
            # task. Only the all-user_message window qualifies: an idle
            # stop, no in-window events, or any agent activity keeps the
            # conservative unknown handling below (never succeeded).
            marker = self._latest_turn(provider_ref).get("submitted_ms")
            window = ([ev for ev in events
                       if (ts := _event_ts(ev)) is not None and ts >= marker]
                      if marker is not None else [])
            if window and all(ev.get("type") == "user_message" for ev in window):
                out["status"] = "running"
                out["stop_reason"] = "turn_pending"
                out["note"] = ("Provider still reports the previous turn's stopped state; "
                               "this turn's window holds only the submitted user_message, "
                               "so the turn is pending, not finished or unknown.")
                return out
            kind, event_id = self._waiting_kind(events)
            if kind:
                out["status"] = "waiting_user"
                out["waiting_kind"] = kind
                if event_id:
                    out["waiting_for_event_id"] = event_id
                return out
            # Completion may only be claimed for a turn THIS adapter
            # submitted (turn marker), and only on completion EVIDENCE:
            # the agent's own lifecycle event closing the turn — a
            # status_update with agent_status=stopped as the newest event
            # of the turn window — plus evidence the turn actually ran
            # (a running lifecycle event or an assistant reply inside the
            # window). An assistant_message alone, brief text, an idle
            # stop, or events from an earlier turn prove nothing.
            if marker is None:
                out["status"] = "unknown"
                out["stop_reason"] = "stopped_no_turn_context"
                out["note"] = ("Manus task is stopped, but this adapter holds no submission "
                               "marker for it, so no turn outcome can be attributed. "
                               "Not assumed succeeded.")
                return out
            if not window:
                out["status"] = "unknown"
                out["stop_reason"] = "stopped_unclassified"
                out["note"] = "No events from this turn were found; outcome not assumed."
                return out
            newest = window[0]
            ntype = newest.get("type")
            if ntype == "error_message":
                out["status"] = "failed"
                out["stop_reason"] = "error_message"
                return out
            if ntype == "status_update" and (newest.get("status_update") or {}).get("agent_status") == "stopped":
                stopped_ts = _event_ts(newest)
                running_ts = [_event_ts(e) for e in window[1:]
                              if e.get("type") == "status_update"
                              and (e.get("status_update") or {}).get("agent_status") == "running"]
                # Conservative tie rule (R1): the stop must be STRICTLY
                # later than every running event of this turn; a running
                # event at the same timestamp cannot be ordered before
                # the stop, so the evidence is ambiguous.
                unambiguous = all(stopped_ts > ts for ts in running_ts)
                activity = unambiguous and (bool(running_ts) or any(
                    e.get("type") == "assistant_message" for e in window[1:]))
                if activity:
                    out["status"] = "succeeded"
                    out["stop_reason"] = "finished"
                    out["completion_evidence"] = "status_update agent_status=stopped closing a turn with in-window activity"
                    out["note"] = "The agent finished this turn; the main task remains open for continuation."
                    return out
                out["status"] = "unknown"
                out["stop_reason"] = "stopped_unclassified"
                out["note"] = ("A stop lifecycle event exists but this turn shows no activity "
                               "(no running event, no reply) — an idle stop is not this turn's success.")
                return out
            if ntype == "user_stop":
                out["status"] = "unknown"
                out["stop_reason"] = "user_stop_event"
                out["note"] = ("The turn's newest event is user_stop; who stopped it (user UI vs "
                               "API) cannot be distinguished, so it is not reported as cancelled.")
                return out
            out["status"] = "unknown"
            out["stop_reason"] = "stopped_unclassified"
            out["note"] = (f"No completion evidence: the turn's newest event is {ntype!r} "
                           "(an assistant reply alone is not completion evidence). "
                           "Any reply is preserved via collect_result, not claimed as success.")
            return out
        out["status"] = "unknown"
        out["note"] = f"Unrecognized Manus status {raw!r}; preserved raw, not guessed."
        return out

    def get_status(self, provider_ref: str) -> dict:
        bound = self._require_binding(provider_ref)
        try:
            payload = self._request("task.detail", params={"task_id": bound})
        except ManusAPIError as e:
            if e.http_status == 404:
                return {"status": "unknown", "provider_ref": provider_ref,
                        "note": "Manus reports no such task (404)."}
            raise
        task_obj = payload.get("task") or {}
        events: list[dict] = []
        if task_obj.get("status") in ("waiting", "stopped"):
            events = self._fetch_messages(bound, max_pages=1)
        out = self._classify(task_obj, events, provider_ref)
        if out.get("status") in ("succeeded", "failed"):
            self._release_conversation_lock(provider_ref)  # turn over: free the conversation
        elif out.get("status") in ("running", "waiting_user", "waiting_external", "unknown"):
            # Still active (unknown included — it is NOT a terminal
            # state): renew our conversation lock so a long-running
            # turn keeps its mutex past the original TTL. The renewal
            # is a short DB operation AFTER the HTTP calls — no row
            # lock is ever held across the network. A False result
            # (lock expired meanwhile) does not break the read: the
            # acquire-side guard still refuses steals while this task
            # is active, and the state is reported for audit.
            turn = self._latest_turn(provider_ref)
            turn_id = self._turn_id or turn.get("turn_id")
            if turn_id:
                out["lock_renewed"] = self._turn_store.renew_conversation_lock(
                    self.agent_id, turn_id, self._amos_task_id)
        return out

    @staticmethod
    def _filtered_artifacts(payload: dict, task_id: str) -> list[dict]:
        out = []
        for a in payload.get("artifacts") or []:
            if a.get("task_id") != task_id:
                continue
            out.append({"artifact_id": a.get("id"), "filename": a.get("filename"),
                        "display_name": a.get("display_name"),
                        "media_type": a.get("content_type"), "category": a.get("type"),
                        # Discovery is not verification: Manus supplies no
                        # sha256 or size, and this adapter does not download
                        # content, so nothing here is verified.
                        "verification_status": "discovered_unverified",
                        "sha256": None, "size_bytes": None,
                        "url": _strip_signed_url(a.get("url")),
                        "url_note": "query string (signature) stripped; re-fetch via artifact.list for a usable link"})
        return out

    def list_artifacts(self, provider_ref: str) -> list[dict]:
        """Filtered artifact descriptors for this agent's main task.
        artifact.list has no task filter, so pages are filtered
        client-side by task_id. URLs are signature-stripped."""
        bound = self._require_binding(provider_ref)
        out: list[dict] = []
        cursor = None
        for _ in range(MAX_MESSAGE_PAGES):
            params: dict = {"limit": 100}
            if cursor:
                params["cursor"] = cursor
            payload = self._request("artifact.list", params=params)
            out.extend(self._filtered_artifacts(payload, bound))
            cursor = payload.get("next_cursor")
            if not cursor:
                break
        return out

    def collect_result(self, provider_ref: str) -> dict:
        bound = self._require_binding(provider_ref)
        st = self.get_status(provider_ref)
        events: list[dict] | None = None
        if st["status"] == "unknown" and st.get("stop_reason") == "stopped_unclassified":
            # get_status reads one page; collect is the deep path — scan
            # the full recent history before giving up on classification.
            events = self._fetch_messages(bound, max_pages=MAX_MESSAGE_PAGES)
            st = self._classify({"status": "stopped"}, events, provider_ref)
        if st["status"] not in ("succeeded", "failed"):
            if st["status"] == "unknown" and st.get("manus_status") == "stopped":
                # No verified outcome — but do not lose information: any
                # reply the agent produced is preserved as an explicitly
                # UNVERIFIED available result, never as an envelope.
                if events is None:
                    events = self._fetch_messages(bound, max_pages=MAX_MESSAGE_PAGES)
                marker = self._latest_turn(provider_ref).get("submitted_ms")
                for ev in events:
                    ets = _event_ts(ev)
                    if marker is not None and (ets is None or ets < marker):
                        continue
                    if ev.get("type") == "assistant_message":
                        st["available_result"] = {
                            "summary": ((ev.get("assistant_message") or {}).get("content") or ""),
                            "verified": False,
                            "note": "Agent reply preserved without completion evidence; "
                                    "not a verified Result Envelope."}
                        break
            return st  # running / waiting_user / unknown — nothing verified to collect
        if events is None:
            events = self._fetch_messages(bound, max_pages=MAX_MESSAGE_PAGES)
        marker = self._latest_turn(provider_ref).get("submitted_ms")
        summary = ""
        completed_ms = None
        for ev in events:  # newest first (validated sort in _fetch_messages)
            ts = _event_ts(ev)
            if ts is None:
                continue
            if marker is not None and ts < marker:
                continue
            if ev.get("type") == "assistant_message" and not summary:
                summary = ((ev.get("assistant_message") or {}).get("content") or "")
                completed_ms = ts
            if ev.get("type") == "error_message" and st["status"] == "failed" and not summary:
                summary = ((ev.get("error_message") or {}).get("message")
                           or (ev.get("error_message") or {}).get("content") or "Manus reported an error.")
                completed_ms = ts
        if completed_ms is None:
            completed_ms = int(time.time() * 1000)
        artifacts = self.list_artifacts(provider_ref)
        warnings = []
        if artifacts:
            listing = ", ".join(f"{a['artifact_id']} ({a['filename']})" for a in artifacts)
            warnings.append(
                f"{len(artifacts)} artifact(s) were DISCOVERED but are NOT in artifacts[] and "
                f"must not be treated as verified: {listing}. The Manus API provides no sha256, "
                "which the AMOS Result Envelope requires, so they remain in the "
                "discovered_unverified state — retrieve them via list_artifacts() for the "
                "future Artifact verification flow.")
        envelope = {
            "protocol_version": "1.0",
            "task_id": self._latest_turn(provider_ref).get("amos_task_id") or provider_ref,
            "agent_id": self.agent_id,
            "provider_ref": provider_ref,
            "status": st["status"],
            "summary": summary,
            "artifacts": [],
            "evidence": [{"kind": "manus_task", "reference": f"manus://task/{bound}",
                          "quote_or_observation": "Result collected from task.listMessages via Manus API v2."}],
            "warnings": warnings,
            "usage": {},
            "completed_at": _ms_to_iso(completed_ms),
        }
        validate_result_envelope(envelope)
        return envelope

    def cancel(self, provider_ref: str) -> dict:
        bound = self._require_binding(provider_ref)
        try:
            self._request("task.stop", http="POST", body={"task_id": bound})
        except ManusAPIError as e:
            if e.http_status == 404:
                return {"status": "unknown", "provider_ref": provider_ref,
                        "note": "Manus reports no such task (404)."}
            if e.error_code == "failed_precondition":
                current = self.get_status(provider_ref)
                current["note"] = "Stop was refused because the task is not running; current status reported instead."
                return current
            raise
        self._release_conversation_lock(provider_ref)
        return {"status": "cancelled", "provider_ref": provider_ref, "manus_status": "stopped",
                "note": "Stop accepted by Manus: the current run is halted. The agent main task "
                        "itself is not deleted and can be resumed with continue_task."}

    def continue_task(self, provider_ref: str, user_input) -> dict:
        bound = self._require_binding(provider_ref)
        # Explicit confirmation payload -> task.confirmAction. The adapter
        # never invents a confirmation: the caller must supply the
        # waiting event_id and a schema-built input.
        if isinstance(user_input, dict) and user_input.get("type") == "confirm_action":
            event_id = user_input.get("event_id")
            if not event_id:
                return {"status": "waiting_user", "provider_ref": provider_ref,
                        "waiting_kind": "confirm_action",
                        "note": "confirm_action input requires the waiting_for_event_id from get_status; nothing was sent."}
            try:
                self._request("task.confirmAction", http="POST",
                              body={"task_id": bound, "event_id": event_id,
                                    "input": user_input.get("input") or {}})
            except ManusTransportError:
                return {"status": "outcome_unknown", "provider_ref": provider_ref,
                        "note": "Confirmation delivery outcome unknown (transport failure); it may "
                                "already be applied. Verify via get_status before repeating it."}
            except ManusAPIError as e:
                if e.http_status is not None and e.http_status >= 500:
                    return {"status": "outcome_unknown", "provider_ref": provider_ref,
                            "note": "Manus returned a server error on confirmAction; outcome unknown. "
                                    "Verify via get_status before repeating it."}
                raise
            # Do not assume the post-confirmation state: re-read it.
            current = self.get_status(provider_ref)
            current["note"] = "Confirmation submitted via task.confirmAction; status re-read from Manus."
            return current
        if isinstance(user_input, str):
            content = user_input
        elif isinstance(user_input, dict):
            raw_content = user_input.get("content")
            if not isinstance(raw_content, str):
                raise ManusConfigError(
                    "continue_task dict input requires a string 'content' field "
                    "(or {'type': 'confirm_action', 'event_id': ..., 'input': {...}})")
            content = raw_content
        else:
            raise ManusConfigError(
                "continue_task input must be a string message or a dict payload; "
                f"got {type(user_input).__name__}")
        if not content.strip():
            raise ManusConfigError("continue_task requires message content or a confirm_action payload")
        # If the agent is waiting for an action confirmation, a plain
        # message must NOT be treated as that confirmation.
        current = self.get_status(provider_ref)
        if current.get("status") == "waiting_user" and current.get("waiting_kind") == "confirm_action":
            return {**current,
                    "note": "Agent is waiting for an action confirmation; a plain message is not "
                            "a confirmation. Pass {'type': 'confirm_action', 'event_id': ..., 'input': {...}} "
                            "to confirm, per get_status waiting_for_event_id."}
        # A continuation is a new turn: record the intent BEFORE sending.
        prior_task = self._latest_turn(bound).get("amos_task_id") or self._amos_task_id
        submitted_ms = int(time.time() * 1000)
        turn = self._turn_store.record_intent(self.agent_id, bound, prior_task, submitted_ms)
        previous_turn_id, self._turn_id = self._turn_id, turn["turn_id"]
        if not self._turn_store.acquire_conversation_lock(self.agent_id, self._turn_id, prior_task,
                                                          previous_turn_id=previous_turn_id):
            self._turn_store.mark(bound, "deferred", {"reason": "conversation_busy", "via": "continue"},
                                  turn_id=self._turn_id)
            raise ConversationBusyError(
                f"agent {self.agent_id} conversation is busy with another task's turn; "
                "continuation not started, safe to retry later")
        try:
            resp = self._request("task.sendMessage", http="POST",
                                 body={"task_id": bound, "message": {"content": content}})
        except ManusTransportError:
            self._turn_store.mark(bound, "outcome_unknown", {"reason": "transport_failure", "via": "continue"}, turn_id=self._turn_id)
            return {"status": "outcome_unknown", "provider_ref": provider_ref,
                    "note": "Continuation delivery outcome unknown (transport failure). Verify via get_status before resending."}
        except ManusAPIError as e:
            if e.http_status is not None and e.http_status >= 500:
                self._turn_store.mark(bound, "outcome_unknown", {"reason": "http_5xx", "via": "continue"}, turn_id=self._turn_id)
                return {"status": "outcome_unknown", "provider_ref": provider_ref,
                        "note": "Manus returned a server error; continuation delivery outcome unknown. "
                                "Verify via get_status before resending."}
            self._turn_store.mark(bound, "failed", {"reason": "rejected", "via": "continue"}, turn_id=self._turn_id)
            raise
        delivery = resp.get("status")
        if delivery in DELIVERED_STATES:
            self._turn_store.mark(bound, "delivered", {"request_id": resp.get("request_id")}, turn_id=self._turn_id)
            return {"status": "running", "provider_ref": provider_ref,
                    "manus_delivery_status": delivery, "request_id": resp.get("request_id")}
        if delivery in WAITING_DELIVERY_STATES:
            self._turn_store.mark(bound, "waiting_user", {"request_id": resp.get("request_id")}, turn_id=self._turn_id)
            return {"status": "waiting_user", "provider_ref": provider_ref,
                    "manus_delivery_status": delivery, "request_id": resp.get("request_id")}
        self._turn_store.mark(bound, "outcome_unknown",
                              {"reason": "unrecognized_delivery_status", "manus_delivery_status": delivery},
                              turn_id=self._turn_id)
        # HTTP 200 with an unrecognized business status is NOT success.
        return {"status": "outcome_unknown", "provider_ref": provider_ref,
                "manus_delivery_status": delivery, "request_id": resp.get("request_id"),
                "note": "Manus accepted the HTTP request but returned an unrecognized delivery "
                        "status; outcome not assumed. Verify via get_status."}

    def stream_events(self, provider_ref: str):
        # Manus offers webhooks, but AMOS has no webhook receiver in this
        # stage; polling via get_status/collect_result is the route.
        raise UnsupportedCapability("stream")
