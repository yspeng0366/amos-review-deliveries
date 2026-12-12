"""Offline mock transport contract for Hark Stage B plan review.

No network, no real account, no real secret. The transport is an
injected in-memory callable; tests drive every failure mode locally.
"""
from __future__ import annotations


class TransportError(Exception):
    pass


class OfflineClient:
    """Assumed contract (to be shape-verified read-only before any real use):
    POST /send  {marker, idempotency_key} -> {task_ref, state}
    GET  /poll?task_ref=...               -> {task_ref, state, reply?}
    GET  /health                          -> {ok: true}
    Auth carrier: Authorization header built in memory only, never logged.
    """

    def __init__(self, transport, secret_provider, clock, sleep,
                 deadline_s=180, poll_interval_s=15, max_polls=12):
        self._transport = transport
        self._secret_provider = secret_provider
        self._clock = clock
        self._sleep = sleep
        self.deadline_s = deadline_s
        self.poll_interval_s = poll_interval_s
        self.max_polls = max_polls
        self._sent_keys = set()
        self.log = []  # metadata only: event names + states, never values

    def __repr__(self):
        return "OfflineClient(<redacted>)"

    def _call(self, method, path, body=None):
        headers = {"Authorization": "Bearer " + self._secret_provider()}
        try:
            status, payload = self._transport(method, path, headers, body)
        except Exception as exc:  # connection error / timeout / lost response
            raise TransportError(type(exc).__name__) from None
        if not isinstance(payload, dict) or not payload:
            raise TransportError("malformed_or_empty_response")
        if status in (401, 403):
            raise TransportError("auth_failed")
        if not (200 <= status < 300):
            raise TransportError(f"http_{status}")
        return payload

    def health(self):
        try:
            payload = self._call("GET", "/health")
        except TransportError:
            self.log.append("health:fail_closed")
            return False
        ok = payload.get("ok") is True
        self.log.append("health:ok" if ok else "health:fail_closed")
        return ok

    def send_once(self, marker, idempotency_key):
        """Exactly one send attempt per key; any ambiguity -> unknown, no resend."""
        if idempotency_key in self._sent_keys:
            self.log.append("send:duplicate_suppressed")
            return {"state": "unknown", "reason": "duplicate_suppressed"}
        self._sent_keys.add(idempotency_key)  # recorded before the attempt
        try:
            payload = self._call("POST", "/send",
                                 {"marker": marker,
                                  "idempotency_key": idempotency_key})
        except TransportError as exc:
            self.log.append("send:unknown")
            return {"state": "unknown", "reason": str(exc)}
        task_ref = payload.get("task_ref")
        if not isinstance(task_ref, str) or not task_ref:
            self.log.append("send:unknown")
            return {"state": "unknown", "reason": "missing_task_ref"}
        self.log.append("send:accepted")
        return {"state": "accepted", "task_ref": task_ref}

    def poll_until(self, task_ref, marker):
        """Read-only polling: <=max_polls, <=deadline; timeout -> unknown."""
        start = self._clock()
        for attempt in range(1, self.max_polls + 1):
            if self._clock() - start > self.deadline_s:
                break
            try:
                payload = self._call("GET", f"/poll?task_ref={task_ref}")
            except TransportError as exc:
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": str(exc), "polls": attempt}
            if payload.get("task_ref") != task_ref:
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "task_ref_mismatch",
                        "polls": attempt}
            state = payload.get("state")
            if state == "terminal":
                reply = payload.get("reply")
                if reply == marker:
                    self.log.append("poll:succeeded")
                    return {"state": "succeeded", "polls": attempt}
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "reply_mismatch",
                        "polls": attempt}
            if state not in ("queued", "running"):
                self.log.append("poll:unknown")
                return {"state": "unknown", "reason": "bad_state",
                        "polls": attempt}
            if attempt < self.max_polls:
                self._sleep(self.poll_interval_s)
        self.log.append("poll:unknown")
        return {"state": "unknown", "reason": "deadline_or_poll_limit",
                "polls": self.max_polls}
