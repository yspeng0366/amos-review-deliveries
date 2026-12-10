"""006 P0-B identity: principals/credentials/audit_outbox + task owner columns.
Precheck: never guess historical task owners (owner stays NULL, not exposed
externally). Downgrade precheck: refuse if cross-owner duplicate
idempotency keys would violate restored global unique constraint."""
import sqlalchemy as sa
from alembic import op

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None

def _offline(bind):
    try:
        from alembic import context
        return context.is_offline_mode()
    except Exception:
        return False

def upgrade():
    bind = op.get_bind()
    # precheck: report ownerless historical tasks, do not assign owners
    if not _offline(bind):
        n = bind.execute(sa.text("SELECT COUNT(*) FROM tasks")).scalar()
        print(f"006 precheck: existing tasks={n}, owner left NULL (not guessed, not externally exposed)")
    op.create_table("principals",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True)))
    op.create_table("credentials",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("principal_id", sa.String(64), sa.ForeignKey("principals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("pepper_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("audience", sa.String(64), nullable=False, server_default="amos-hub"),
        sa.Column("scopes", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("issued_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("rotation_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("last_used_at", sa.DateTime(timezone=True)))
    op.create_table("audit_outbox",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("dedupe_key", sa.String(128), nullable=False, unique=True),
        sa.Column("payload", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)))
    for col, typ in [("owner_principal_id", sa.String(64)), ("created_by_principal_id", sa.String(64)),
                     ("execution_id", sa.String(64)), ("lease_id", sa.String(64)),
                     ("content_digest", sa.String(64))]:
        op.add_column("tasks", sa.Column(col, typ, nullable=True))
    op.add_column("tasks", sa.Column("claim_count", sa.Integer, nullable=False, server_default="0"))
    op.add_column("tasks", sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("cancel_requested", sa.Boolean, nullable=False, server_default=sa.false()))
    # composite idempotency replaces global unique (name differs by dialect; drop if exists)
    insp = sa.inspect(bind) if not _offline(bind) else None
    for uc in (insp.get_unique_constraints("tasks") if insp else []):
        if uc["column_names"] == ["idempotency_key"]:
            with op.batch_alter_table("tasks") as b:
                b.drop_constraint(uc["name"], type_="unique")
    with op.batch_alter_table("tasks") as b:
        b.create_unique_constraint("uq_task_owner_idempotency",
                                   ["owner_principal_id", "idempotency_key"])
    op.create_index("ix_tasks_owner", "tasks", ["owner_principal_id"])
    op.add_column("audit_log", sa.Column("dedupe_key", sa.String(128), nullable=True))
    op.create_unique_constraint("uq_audit_log_dedupe", "audit_log", ["dedupe_key"])
    op.add_column("audit_log", sa.Column("event_fingerprint", sa.String(64), nullable=True))
    with op.batch_alter_table("tasks") as b:
        b.create_foreign_key("fk_tasks_owner", "principals", ["owner_principal_id"], ["id"], ondelete="SET NULL")
        b.create_foreign_key("fk_tasks_created_by", "principals", ["created_by_principal_id"], ["id"], ondelete="SET NULL")
    op.create_table("bootstrap_state",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("admin_principal_id", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True)))
    op.create_table("providers",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False, unique=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True)))
    op.create_table("system_config",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("value", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("updated_at", sa.DateTime(timezone=True)))

def downgrade():
    bind = op.get_bind()
    dup = 0 if _offline(bind) else bind.execute(sa.text(
        "SELECT COUNT(*) FROM (SELECT idempotency_key FROM tasks "
        "WHERE idempotency_key IS NOT NULL GROUP BY idempotency_key HAVING COUNT(*) > 1) d")).scalar()
    if dup:
        raise RuntimeError(f"downgrade refused: {dup} cross-owner duplicate idempotency keys; data not modified")
    if bind.dialect.name == "postgresql":
        op.drop_constraint("fk_tasks_owner", "tasks", type_="foreignkey")
        op.drop_constraint("fk_tasks_created_by", "tasks", type_="foreignkey")
    else:
        with op.batch_alter_table("tasks") as b:
            b.drop_constraint("fk_tasks_owner", type_="foreignkey")
            b.drop_constraint("fk_tasks_created_by", type_="foreignkey")
    op.drop_index("ix_tasks_owner", table_name="tasks")
    with op.batch_alter_table("tasks") as b:
        b.drop_constraint("uq_task_owner_idempotency", type_="unique")
        b.create_unique_constraint("uq_tasks_idempotency_key", ["idempotency_key"])
        for col in ["owner_principal_id", "created_by_principal_id", "execution_id", "lease_id",
                    "content_digest", "claim_count", "deadline_at", "cancel_requested"]:
            b.drop_column(col)
    op.drop_table("system_config"); op.drop_table("providers"); op.drop_table("bootstrap_state")
    op.drop_constraint("uq_audit_log_dedupe", "audit_log", type_="unique")
    op.drop_column("audit_log", "event_fingerprint")
    op.drop_column("audit_log", "dedupe_key")
    op.drop_table("audit_outbox"); op.drop_table("credentials"); op.drop_table("principals")
