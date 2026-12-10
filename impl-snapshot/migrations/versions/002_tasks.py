"""Task infrastructure: tasks, task_events, artifacts.

Revision ID: 002
Revises: 001
"""
from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "tasks",
        sa.Column("task_id", sa.String(64), primary_key=True),
        sa.Column("parent_task_id", sa.String(64), sa.ForeignKey("tasks.task_id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(300), nullable=False, server_default=""),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("requester", sa.String(100), nullable=False, server_default="user"),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("agent_id", sa.String(64), nullable=True),
        sa.Column("required_agents", sa.JSON(), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("provider_ref", sa.String(200), nullable=True),
        sa.Column("idempotency_key", sa.String(200), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.JSON(), nullable=True),
        sa.Column("lease_owner", sa.String(100), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fencing_token", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tasks_idempotency_key", "tasks", ["idempotency_key"], unique=True)
    op.create_table(
        "task_events",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("task_id", sa.String(64), sa.ForeignKey("tasks.task_id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "artifacts",
        sa.Column("artifact_id", sa.String(64), primary_key=True),
        sa.Column("task_id", sa.String(64), sa.ForeignKey("tasks.task_id", ondelete="SET NULL"), nullable=True),
        sa.Column("agent_id", sa.String(64), nullable=True),
        sa.Column("filename", sa.String(300), nullable=False),
        sa.Column("media_type", sa.String(200), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("storage_backend", sa.String(32), nullable=True),
        sa.Column("storage_key", sa.String(500), nullable=True),
        sa.Column("verification_status", sa.String(32), nullable=False, server_default="discovered_unverified"),
        sa.Column("source", sa.String(32), nullable=False, server_default="adapter"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

def downgrade():
    op.drop_table("artifacts")
    op.drop_table("task_events")
    op.drop_index("ix_tasks_idempotency_key", table_name="tasks")
    op.drop_table("tasks")
