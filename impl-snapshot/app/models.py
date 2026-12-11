"""DB models for Milestone 1.

Source of truth for schema intent: schemas/agent-manifest.schema.json
PostgreSQL is the production target; SQLite is used for local dev/tests.
JSON columns map to JSONB on PostgreSQL via SQLAlchemy's generic JSON type.
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, Integer, BigInteger, DateTime, JSON, ForeignKey, UniqueConstraint, Text, Index, CheckConstraint, text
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
    task_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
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
    owner_principal_id: Mapped[str | None] = mapped_column(ForeignKey("principals.id", ondelete="SET NULL"), nullable=True, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    execution_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    uploaded_by_principal_id: Mapped[str | None] = mapped_column(ForeignKey("principals.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        Index("uq_artifact_task_idem", "task_id", "idempotency_key", unique=True,
              sqlite_where=text("idempotency_key IS NOT NULL"),
              postgresql_where=text("idempotency_key IS NOT NULL")),
        Index("ix_artifact_task_created", "task_id", "created_at"),
    )

class ArtifactReclaimOp(Base):
    """P0-C2 orphan reclaim ledger (object_delete + multipart_abort)."""
    __tablename__ = "artifact_reclaim_ops"
    __table_args__ = (
        Index("uq_reclaim_object_pending", "storage_key", unique=True,
              sqlite_where=text("op_type='object_delete' AND status IN ('pending','retryable')"),
              postgresql_where=text("op_type='object_delete' AND status IN ('pending','retryable')")),
        Index("uq_reclaim_multipart_pending", "storage_key", "upload_id", unique=True,
              sqlite_where=text("op_type='multipart_abort' AND status IN ('pending','retryable')"),
              postgresql_where=text("op_type='multipart_abort' AND status IN ('pending','retryable')")),
    )
    op_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    op_type: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    key_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    upload_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    initiated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_modified: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    candidate_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    claimed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claim_generation: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claim_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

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


class ClaimRequest(Base):
    __tablename__ = "claim_requests"
    __table_args__ = (UniqueConstraint("principal_id", "claim_request_id", name="uq_claim_req"), Index("ix_claim_req_created", "created_at"))
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    principal_id: Mapped[str] = mapped_column(ForeignKey("principals.id", ondelete="CASCADE"), nullable=False)
    claim_request_id: Mapped[str] = mapped_column(String(100), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    response_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class LeaseReceipt(Base):
    __tablename__ = "lease_receipts"
    __table_args__ = (UniqueConstraint("task_id", "lease_id", "action", name="uq_lease_receipt"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    lease_id: Mapped[str] = mapped_column(String(64), nullable=False)
    principal_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False)
    execution_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_status: Mapped[str] = mapped_column(String(32), nullable=False)
    response_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class RateLimitBucket(Base):
    __tablename__ = "rate_limit_buckets"
    principal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

class LongPollConfig(Base):
    __tablename__ = "long_poll_config"
    __table_args__ = (CheckConstraint("id = 1", name="ck_lp_config_id"),
                      CheckConstraint("active_g >= 1 AND active_g <= 64", name="ck_lp_config_g"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    active_g: Mapped[int] = mapped_column(Integer, nullable=False)
    config_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    pending_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str | None] = mapped_column(String(100), nullable=True)

class LongPollSlot(Base):
    __tablename__ = "long_poll_slots"
    __table_args__ = (
        Index("uq_lp_global_slot", "slot", unique=True,
              sqlite_where=text("scope = 'global'"), postgresql_where=text("scope = 'global'")),
        Index("uq_lp_principal_slot", "principal_id", "slot", unique=True,
              sqlite_where=text("scope = 'principal'"), postgresql_where=text("scope = 'principal'")),
        Index("ix_lp_expires", "expires_at"),
        CheckConstraint("(scope='global' AND principal_id IS NULL AND slot>=0 AND slot<=63) OR (scope='principal' AND principal_id IS NOT NULL AND slot>=0 AND slot<=3)", name="ck_lp_slot"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    principal_id: Mapped[str | None] = mapped_column(ForeignKey("principals.id", ondelete="CASCADE"), nullable=True)
    slot: Mapped[int] = mapped_column(Integer, nullable=False)
    holder_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    config_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
