"""Adapter turn persistence + dispatch idempotency records.

Revision ID: 003
Revises: 002
"""
from alembic import op
import sqlalchemy as sa

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "adapter_turns",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("provider_ref", sa.String(200), nullable=False),
        sa.Column("amos_task_id", sa.String(64), nullable=True),
        sa.Column("submitted_ms", sa.Integer(), nullable=False),
        sa.Column("delivery_status", sa.String(32), nullable=False, server_default="intent"),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_adapter_turns_ref", "adapter_turns", ["provider_ref"])
    op.create_table(
        "dispatches",
        sa.Column("task_id", sa.String(64), sa.ForeignKey("tasks.task_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("provider_ref", sa.String(200), nullable=True),
        sa.Column("submit_status", sa.String(32), nullable=False, server_default="intent"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )

def downgrade():
    op.drop_table("dispatches")
    op.drop_index("ix_adapter_turns_ref", table_name="adapter_turns")
    op.drop_table("adapter_turns")
