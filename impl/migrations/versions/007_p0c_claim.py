"""007 P0-C1 claim/lease: task_type, cancel/progress cols, claim_requests,
lease_receipts, rate_limit_buckets, long_poll_slots/config."""
import json
import sqlalchemy as sa
from alembic import op

revision = "007"
down_revision = "006"
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    op.add_column("tasks", sa.Column("task_type", sa.String(100), nullable=True))
    op.add_column("tasks", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("last_progress_at", sa.DateTime(timezone=True), nullable=True))
    # deterministic backfill: valid non-empty payload task_type only (skip offline)
    from alembic import context as _ctx
    rows = [] if _ctx.is_offline_mode() else bind.execute(
        sa.text("SELECT task_id, payload FROM tasks")).fetchall()
    for task_id, payload in rows:
        if isinstance(payload, str):
            try: payload = json.loads(payload)
            except Exception: payload = {}
        tt = (payload or {}).get("task_type") if isinstance(payload, dict) else None
        if isinstance(tt, str) and tt.strip():
            bind.execute(sa.text("UPDATE tasks SET task_type=:tt WHERE task_id=:id"),
                         {"tt": tt, "id": task_id})
    op.create_index("ix_tasks_status_type_created", "tasks", ["status", "task_type", "created_at"])
    op.create_index("ix_tasks_status_lease_exp", "tasks", ["status", "lease_expires_at"])
    op.create_index("ix_tasks_status_deadline", "tasks", ["status", "deadline_at"])
    op.create_table("claim_requests",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("principal_id", sa.String(64), sa.ForeignKey("principals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("claim_request_id", sa.String(100), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("response_json", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("principal_id", "claim_request_id", name="uq_claim_req"))
    op.create_index("ix_claim_req_created", "claim_requests", ["created_at"])
    op.create_table("lease_receipts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("task_id", sa.String(64), nullable=False),
        sa.Column("lease_id", sa.String(64), nullable=False),
        sa.Column("principal_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("fencing_token", sa.Integer, nullable=False),
        sa.Column("execution_id", sa.String(64), nullable=True),
        sa.Column("result_status", sa.String(32), nullable=False),
        sa.Column("response_json", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("task_id", "lease_id", "action", name="uq_lease_receipt"))
    op.create_table("rate_limit_buckets",
        sa.Column("principal_id", sa.String(64), primary_key=True),
        sa.Column("bucket_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("count", sa.Integer, nullable=False, server_default="0"))
    op.create_table("long_poll_config",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("active_g", sa.Integer, nullable=False),
        sa.Column("config_epoch", sa.BigInteger, nullable=False, server_default="1"),
        sa.Column("state", sa.String(16), nullable=False, server_default="active"),
        sa.Column("pending_g", sa.Integer, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("updated_by", sa.String(100), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_lp_config_id"),
        sa.CheckConstraint("active_g >= 1 AND active_g <= 64", name="ck_lp_config_g"))
    op.create_table("long_poll_slots",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("principal_id", sa.String(64), sa.ForeignKey("principals.id", ondelete="CASCADE"), nullable=True),
        sa.Column("slot", sa.Integer, nullable=False),
        sa.Column("holder_id", sa.String(64), nullable=False),
        sa.Column("config_epoch", sa.BigInteger, nullable=False, server_default="1"),
        sa.Column("acquired_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("(scope='global' AND principal_id IS NULL AND slot>=0 AND slot<=63) OR (scope='principal' AND principal_id IS NOT NULL AND slot>=0 AND slot<=3)", name="ck_lp_slot"))
    op.create_index("uq_lp_global_slot", "long_poll_slots", ["slot"], unique=True,
                    sqlite_where=sa.text("scope = 'global'"), postgresql_where=sa.text("scope = 'global'"))
    op.create_index("uq_lp_principal_slot", "long_poll_slots", ["principal_id", "slot"], unique=True,
                    sqlite_where=sa.text("scope = 'principal'"), postgresql_where=sa.text("scope = 'principal'"))
    op.create_index("ix_lp_expires", "long_poll_slots", ["expires_at"])
    op.create_index("ix_lp_holder", "long_poll_slots", ["holder_id"])

def downgrade():
    op.drop_table("long_poll_slots")
    op.drop_table("long_poll_config")
    op.drop_table("rate_limit_buckets")
    op.drop_table("lease_receipts")
    op.drop_index("ix_claim_req_created", table_name="claim_requests")
    op.drop_table("claim_requests")
    op.drop_index("ix_tasks_status_deadline", table_name="tasks")
    op.drop_index("ix_tasks_status_lease_exp", table_name="tasks")
    op.drop_index("ix_tasks_status_type_created", table_name="tasks")
    with op.batch_alter_table("tasks") as b:
        b.drop_column("last_progress_at")
        b.drop_column("cancel_requested_at")
        b.drop_column("task_type")
