"""Adapter SDK — unified interface per FINAL_ARCHITECTURE §6.

Contract:
- Every adapter implements discover_capabilities / authorize / revoke /
  health_check / submit / get_status / collect_result / cancel / continue_task.
- A capability the adapter (or the underlying product) does not support MUST
  raise UnsupportedCapability or return a standard unsupported result.
  It must never fake success.
- External agent output is untrusted data; adapters return it as data only.

Unified submit-outcome contract (SubmitResult.status, see SUBMIT_STATUSES):
- running / waiting_user / waiting_external: the submission was accepted.
- failed: the submission itself was definitively rejected or failed.
- outcome_unknown: the request MAY have been delivered but its outcome
  cannot be confirmed (transport failure, timeout, server 5xx). It must
  never be auto-retried and never be reported as failed or running; the
  caller verifies through get_status / collect_result before any resend.
  At the AMOS task level (schemas/task-envelope.schema.json) an
  outcome_unknown submission corresponds to task status "unknown".
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

class UnsupportedCapability(Exception):
    def __init__(self, capability: str):
        self.capability = capability
        super().__init__(f"unsupported: {capability}")
    def to_result(self):
        return {"status": "unsupported", "capability": self.capability}

@dataclass
class AdapterHealth:
    status: str  # healthy|degraded|unhealthy|unknown
    detail: str = ""

# The unified submit-outcome vocabulary for every adapter (see the module
# docstring for semantics). Adapters that cannot produce a value simply
# never return it; the vocabulary itself is shared.
SUBMIT_STATUSES = ["running", "waiting_user", "waiting_external", "failed", "outcome_unknown"]

@dataclass
class SubmitResult:
    provider_ref: str
    status: str  # one of SUBMIT_STATUSES
    detail: dict = field(default_factory=dict)

class ConversationBusyError(Exception):
    """The adapter's shared external conversation is busy with another
    task's active turn. The submission PROVABLY did not start (no
    external request was made), so the caller may safely retry later —
    unlike outcome_unknown, nothing needs verification first."""


class BaseAdapter(ABC):
    adapter_type: str = "base"
    def __init__(self, agent_id: str, config: dict | None = None):
        self.agent_id = agent_id
        self.config = config or {}
        self._authorized = False

    @abstractmethod
    def discover_capabilities(self) -> list[dict]: ...
    def authorize(self, scopes: list[str] | None = None) -> dict:
        # Default: no machine authorization exists. Subclasses with a real
        # official OAuth/API flow override this.
        raise UnsupportedCapability("authorize")
    def revoke(self) -> dict:
        self._authorized = False
        return {"status": "revoked", "agent_id": self.agent_id}
    @abstractmethod
    def health_check(self) -> AdapterHealth: ...
    @abstractmethod
    def submit(self, task: dict) -> SubmitResult: ...
    @abstractmethod
    def get_status(self, provider_ref: str) -> dict: ...
    # alias required by some callers in the brief (status)
    def status(self, provider_ref: str) -> dict:
        return self.get_status(provider_ref)
    @abstractmethod
    def collect_result(self, provider_ref: str) -> dict: ...
    @abstractmethod
    def cancel(self, provider_ref: str) -> dict: ...
    def continue_task(self, provider_ref: str, user_input: Any) -> dict:
        raise UnsupportedCapability("continue")
    # Python keyword-safe alias matching the brief's `continue` name
    def continue_(self, provider_ref: str, user_input: Any) -> dict:
        return self.continue_task(provider_ref, user_input)
    def stream_events(self, provider_ref: str):
        raise UnsupportedCapability("stream")
