"""008 P0-C2 artifacts: owner/idempotency/execution/uploader cols,
partial unique index, artifact_reclaim_ops ledger."""
import sqlalchemy as sa
from alembic import op

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    op.add_column("artifacts", sa.Column("owner_principal_id", sa.String(64),
                  sa.ForeignKey("principals.id", ondelete="SET NULL"), nullable=True))
    op.add_column("artifacts", sa.Column("idempotency_key", sa.String(128), nullable=True))
    op.add_column("artifacts", sa.Column("execution_id", sa.String(64), nullable=True))
    op.add_column("artifacts", sa.Column("uploaded_by_principal_id", sa.String(64),
                  sa.ForeignKey("principals.id", ondelete="SET NULL"), nullable=True))
    # deterministic backfill: owner from task; NULL-owner history stays NULL
    from alembic import context as _ctx
    if not _ctx.is_offline_mode():
        bind.execute(sa.text(
            "UPDATE artifacts SET owner_principal_id = (SELECT owner_principal_id FROM tasks "
            "WHERE tasks.task_id = artifacts.task_id) WHERE task_id IS NOT NULL"))
    op.create_index("ix_artifacts_owner", "artifacts", ["owner_principal_id"])
    op.create_index("uq_artifact_task_idem", "artifacts", ["task_id", "idempotency_key"],
                    unique=True, sqlite_where=sa.text("idempotency_key IS NOT NULL"),
                    postgresql_where=sa.text("idempotency_key IS NOT NULL"))
    op.create_index("ix_artifact_task_created", "artifacts", ["task_id", "created_at"])
    op.create_table("artifact_reclaim_ops",
        sa.Column("op_id", sa.String(64), primary_key=True),
        sa.Column("op_type", sa.String(32), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("key_sha256", sa.String(64), nullable=True),
        sa.Column("upload_id", sa.String(500), nullable=True),
        sa.Column("initiated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("size_bytes", sa.BigInteger, nullable=True),
        sa.Column("last_modified", sa.DateTime(timezone=True), nullable=True),
        sa.Column("candidate_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("claimed_by", sa.String(64), nullable=True),
        sa.Column("claim_generation", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claim_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("uq_reclaim_object_pending", "artifact_reclaim_ops", ["storage_key"],
                    unique=True,
                    sqlite_where=sa.text("op_type='object_delete' AND status IN ('pending','retryable')"),
                    postgresql_where=sa.text("op_type='object_delete' AND status IN ('pending','retryable')"))
    op.create_index("uq_reclaim_multipart_pending", "artifact_reclaim_ops",
                    ["storage_key", "upload_id"], unique=True,
                    sqlite_where=sa.text("op_type='multipart_abort' AND status IN ('pending','retryable')"),
                    postgresql_where=sa.text("op_type='multipart_abort' AND status IN ('pending','retryable')"))

def downgrade():
    op.drop_index("uq_reclaim_multipart_pending", table_name="artifact_reclaim_ops")
    op.drop_index("uq_reclaim_object_pending", table_name="artifact_reclaim_ops")
    op.drop_table("artifact_reclaim_ops")
    op.drop_index("ix_artifact_task_created", table_name="artifacts")
    op.drop_index("uq_artifact_task_idem", table_name="artifacts")
    op.drop_index("ix_artifacts_owner", table_name="artifacts")
    with op.batch_alter_table("artifacts") as b:
        b.drop_column("uploaded_by_principal_id")
        b.drop_column("execution_id")
        b.drop_column("idempotency_key")
        b.drop_column("owner_principal_id")
