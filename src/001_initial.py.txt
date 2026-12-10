"""001 initial: agents, agent_capabilities, audit_log, manual_handoffs

Revision ID: 001
Note: nullability of 14 columns was aligned to app/models.py during M2-0
verification (alembic check). This migration had never been deployed to
any production database before that alignment, so it was amended in place
rather than adding a corrective revision.
For local dev/tests the app also supports SQLAlchemy create_all (app/db.py:init_db),
which produces exactly these tables. Production PostgreSQL uses this migration.
"""
from alembic import op
import sqlalchemy as sa

revision = "001"
down_revision = None

def upgrade():
    op.create_table("agents",
        sa.Column("agent_id", sa.String(64), primary_key=True),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("provider", sa.String(200), nullable=False),
        sa.Column("product_version", sa.String(100)),
        sa.Column("adapter_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="unverified"),
        sa.Column("auth_method", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("secret_ref", sa.String(300)),
        sa.Column("scopes", sa.JSON, nullable=False),
        sa.Column("limits", sa.JSON, nullable=False),
        sa.Column("known_limits", sa.JSON, nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("revision", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table("agent_capabilities",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("agent_id", sa.String(64), sa.ForeignKey("agents.agent_id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("direction", sa.String(32), nullable=False),
        sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("evidence_url", sa.String(500)),
        sa.Column("supports_status", sa.Boolean, nullable=False), sa.Column("supports_result", sa.Boolean, nullable=False),
        sa.Column("supports_cancel", sa.Boolean, nullable=False), sa.Column("supports_stream", sa.Boolean, nullable=False),
        sa.Column("supports_webhook", sa.Boolean, nullable=False),
        sa.Column("notes", sa.Text, nullable=False),
        sa.UniqueConstraint("agent_id", "name", "direction", name="uq_agent_cap"),
    )
    op.create_table("audit_log",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("actor", sa.String(100), nullable=False), sa.Column("action", sa.String(100), nullable=False),
        sa.Column("agent_id", sa.String(64)), sa.Column("detail", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table("manual_handoffs",
        sa.Column("provider_ref", sa.String(64), primary_key=True),
        sa.Column("agent_id", sa.String(64), nullable=False),
        sa.Column("task_id", sa.String(64), nullable=False),
        sa.Column("objective", sa.Text, nullable=False), sa.Column("task_card", sa.Text, nullable=False),
        sa.Column("status", sa.String(32), nullable=False), sa.Column("returned_result", sa.JSON),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

def downgrade():
    for t in ("manual_handoffs", "audit_log", "agent_capabilities", "agents"):
        op.drop_table(t)
