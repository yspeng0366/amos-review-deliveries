"""DB models for Milestone 1.

Source of truth for schema intent: schemas/agent-manifest.schema.json
PostgreSQL is the production target; SQLite is used for local dev/tests.
JSON columns map to JSONB on PostgreSQL via SQLAlchemy's generic JSON type.
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, Integer, BigInteger, DateTime, JSON, ForeignKey, UniqueConstraint, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base

def utcnow():
    return datetime.now(timezone.utc)

def new_id():
    return uuid.uuid4().hex

AGENT_STATUSES = ["unverified", "configured", "healthy", "degraded", "disabled", "revoked"]
ADAPTER_TYPES = ["a2a", "mcp", "rest", "webhook", "browser", "email", "manual_handoff", "local_worker", "cli"]

class Agent(Base):
    __tablename__ = "agents"
    agent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    provider: Mapped[str] = mapped_column(String(200), nullable=False)
    product_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    adapter_type: Mapped[str] = mapped_column(String(32), nullable=False, default="manual_handoff")
    # Connection status: one of AGENT_STATUSES. New agents MUST start unverified.
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unverified")
    auth_method: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    # Only a reference (e.g. vault://..., env:NAME). Never a secret value.
    secret_ref: Mapped[str | None] = mapped_column(String(300), nullable=True)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    limits: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # rate_limit, max_concurrency, data_regions
    known_limits: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # optimistic-lock / record version
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    capabilities: Mapped[list["AgentCapability"]] = relationship(back_populates="agent", cascade="all, delete-orphan")

class AgentCapability(Base):
    __tablename__ = "agent_capabilities"
    __table_args__ = (UniqueConstraint("agent_id", "name", "direction", name="uq_agent_cap"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.agent_id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)  # inbound_to_agent|agent_to_tool|agent_to_agent|human_handoff
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evidence_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    supports_status: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_result: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_cancel: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_stream: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_webhook: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    agent: Mapped["Agent"] = relationship(back_populates="capabilities")

class AuditLog(Base):
    """Append-only audit. Never store secret values here."""
    __tablename__ = "audit_log"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    actor: Mapped[str] = mapped_column(String(100), default="system")
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    dedupe_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    event_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

# --- Task infrastructure (full-project build) -------------------------------
# Task lifecycle vocabulary mirrors schemas/task-envelope.schema.json.
TASK_STATUSES = ["draft", "validating", "planned", "approval_required", "queued",
                 "dispatched", "running", "waiting_external", "waiting_user",
                 "verifying", "succeeded", "partial", "failed", "cancelled",
                 "timed_out", "unknown"]
TASK_TERMINAL = ["succeeded", "partial", "failed", "cancelled", "timed_out"]

class Task(Base):
    """A unit of work coordinated by Muse and executed by one agent
    (or, for a parent task, by a set of child tasks). PostgreSQL is the
    source of truth; queues only wake workers up."""
    __tablename__ = "tasks"
    task_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    parent_task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.task_id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    requester: Mapped[str] = mapped_column(String(100), nullable=False, default="user")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # executing agent (null for parent tasks)
    required_agents: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # user-mandated agents (parent tasks)
    plan: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # constraints, inputs, output requirements
    provider_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)  # adapter-side reference after dispatch
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    owner_principal_id: Mapped[str | None] = mapped_column(ForeignKey("principals.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by_principal_id: Mapped[str | None] = mapped_column(ForeignKey("principals.id", ondelete="SET NULL"), nullable=True)
    execution_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claim_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    content_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    __table_args__ = (UniqueConstraint("owner_principal_id", "idempotency_key", name="uq_task_owner_idempotency"),)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # validated Result Envelope or coordinator synthesis
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # increments on every lease acquisition
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    events: Mapped[list["TaskEvent"]] = relationship(back_populates="task", cascade="all, delete-orphan")

class TaskEvent(Base):
    """Append-only per-task event trail (state changes, dispatch attempts,
    adapter outcomes). Never contains secret values."""
    __tablename__ = "task_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    task: Mapped["Task"] = relationship(back_populates="events")

class Artifact(Base):
    """A file produced by (or for) a task. An artifact is 'verified' only
    when its bytes were hashed by AMOS itself; metadata-only discoveries
    stay 'discovered_unverified' forever until bytes are ingested."""
    __tablename__ = "artifacts"
    artifact_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.task_id", ondelete="SET NULL"), nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    filename: Mapped[str] = mapped_column(String(300), nullable=False)
    media_type: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_backend: Mapped[str | None] = mapped_column(String(32), nullable=True)  # local|minio
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="discovered_unverified")  # verified|discovered_unverified
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="adapter")  # adapter|upload|coordinator
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class AgentConversationLock(Base):
    """DB-persisted per-agent conversation mutex (M2-1D-C R2).

    A Cue Agent's remote side is ONE shared conversation; concurrent
    AMOS turns on it cannot be reliably attributed, so submissions are
    serialized: at most one active turn per agent. The lock is held by
    a turn (turn_id) and expires (expires_at) so a crashed holder never
    wedges the agent forever."""
    __tablename__ = "agent_conversation_locks"
    agent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    turn_id: Mapped[str] = mapped_column(String(32), nullable=False)
    amos_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AdapterTurn(Base):
    """Persistent adapter turn context (M2-FINAL-R1, issues 1 & 8).

    One row per submission INTENT, written BEFORE the external request
    is sent. It survives adapter instance rebuilds and process restarts,
    so completion attribution never depends on in-memory state.
    delivery_status: intent | delivered | waiting_user | outcome_unknown
    """
    __tablename__ = "adapter_turns"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    amos_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    submitted_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)  # intent time (ms epoch), recorded pre-request; BigInteger: ms epoch overflows PG INTEGER (found by R2 PG test)
    delivery_status: Mapped[str] = mapped_column(String(32), nullable=False, default="intent")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

class DispatchRecord(Base):
    """Persistent external-dispatch record (M2-FINAL-R1, issue 2).

    One row per AMOS task that has been (or is being) submitted to an
    external adapter. Its existence is the dispatch-idempotency guard:
    a task with a record is never submitted twice; recovery goes through
    poll/collect, and outcome_unknown is never auto-retried.
    """
    __tablename__ = "dispatches"
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id", ondelete="CASCADE"), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    submit_status: Mapped[str] = mapped_column(String(32), nullable=False, default="intent")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

class ManualHandoff(Base):
    """A task handed to a human to carry to an external agent, and its returned result."""
    __tablename__ = "manual_handoffs"
    provider_ref: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(String(64), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    task_card: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="waiting_user")  # waiting_user|returned|cancelled
    returned_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


PRINCIPAL_TYPES = ["chatgpt", "muse", "admin"]

class Principal(Base):
    __tablename__ = "principals"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")  # active|disabled|revoked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class Credential(Base):
    __tablename__ = "credentials"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    principal_id: Mapped[str] = mapped_column(ForeignKey("principals.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    pepper_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    audience: Mapped[str] = mapped_column(String(64), nullable=False, default="amos-hub")
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rotation_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class AuditOutbox(Base):
    __tablename__ = "audit_outbox"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    dedupe_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")  # pending|delivered|failed
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BootstrapState(Base):
    """Single-row lock: PK=1 insert succeeds exactly once (atomic bootstrap)."""
    __tablename__ = "bootstrap_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_principal_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class Provider(Base):
    __tablename__ = "providers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class SystemConfig(Base):
    __tablename__ = "system_config"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
