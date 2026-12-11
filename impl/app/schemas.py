from pydantic import BaseModel, Field, field_validator
from typing import Any
from .secret_ref import validate_secret_ref

class CapabilityIn(BaseModel):
    name: str
    direction: str = "inbound_to_agent"
    verified: bool = False
    evidence_url: str | None = None
    supports_status: bool = False
    supports_result: bool = False
    supports_cancel: bool = False
    supports_stream: bool = False
    supports_webhook: bool = False
    notes: str = ""

class CapabilityOut(CapabilityIn):
    pass

class AgentCreate(BaseModel):
    agent_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$")
    display_name: str
    provider: str
    product_version: str | None = None
    adapter_type: str = "manual_handoff"
    # status is intentionally NOT accepted on create: new agents always start unverified.
    auth_method: str = "manual"
    secret_ref: str | None = None
    scopes: list[str] = []
    limits: dict[str, Any] = {}
    known_limits: list[str] = []
    capabilities: list[CapabilityIn] = []

    @field_validator("secret_ref")
    @classmethod
    def _secret_ref_must_be_reference(cls, v):
        return validate_secret_ref(v)

class AgentUpdate(BaseModel):
    expected_revision: int | None = None
    display_name: str | None = None
    provider: str | None = None
    product_version: str | None = None
    adapter_type: str | None = None
    auth_method: str | None = None
    secret_ref: str | None = None
    scopes: list[str] | None = None
    limits: dict[str, Any] | None = None
    known_limits: list[str] | None = None

    @field_validator("secret_ref")
    @classmethod
    def _secret_ref_must_be_reference(cls, v):
        return validate_secret_ref(v)

class StatusChange(BaseModel):
    expected_revision: int | None = None
    status: str  # configured|healthy|degraded|disabled|revoked|unverified
    verified_at: str | None = None

class AgentOut(BaseModel):
    agent_id: str
    display_name: str
    provider: str
    product_version: str | None = None
    adapter_type: str
    status: str
    auth: dict[str, Any]
    limits: dict[str, Any]
    known_limits: list[str]
    verified_at: str | None = None
    revision: int
    capabilities: list[CapabilityOut] = []

def agent_to_out(a) -> dict:
    return {
        "agent_id": a.agent_id,
        "display_name": a.display_name,
        "provider": a.provider,
        "product_version": a.product_version,
        "adapter_type": a.adapter_type,
        "status": a.status,
        "auth": {"method": a.auth_method, "secret_ref": a.secret_ref, "scopes": a.scopes or []},
        "limits": a.limits or {},
        "known_limits": a.known_limits or [],
        "verified_at": a.verified_at.isoformat() if a.verified_at else None,
        "revision": a.revision,
        "capabilities": [
            {"name": c.name, "direction": c.direction, "verified": c.verified, "evidence_url": c.evidence_url,
             "supports_status": c.supports_status, "supports_result": c.supports_result,
             "supports_cancel": c.supports_cancel, "supports_stream": c.supports_stream,
             "supports_webhook": c.supports_webhook, "notes": c.notes}
            for c in a.capabilities
        ],
    }

class AgentTransition(BaseModel):
    expected_revision: int
    expected_status: str
    status: str
    capabilities: list[CapabilityIn]
