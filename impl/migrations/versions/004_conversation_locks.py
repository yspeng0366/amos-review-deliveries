"""agent conversation locks (M2-1D-C R2)

Revision ID: 004
Revises: 003
"""
from alembic import op
import sqlalchemy as sa

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "agent_conversation_locks",
        sa.Column("agent_id", sa.String(64), primary_key=True),
        sa.Column("turn_id", sa.String(32), nullable=False),
        sa.Column("amos_task_id", sa.String(64), nullable=True),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )

def downgrade():
    op.drop_table("agent_conversation_locks")
