"""review bridge"""
from alembic import op
import sqlalchemy as sa
revision="006"; down_revision="005"
def upgrade():
    op.create_table("review_tasks",sa.Column("id",sa.String(32),primary_key=True),sa.Column("task_id",sa.String(64),nullable=False),sa.Column("version_id",sa.String(64),nullable=False),sa.Column("source_sha",sa.String(64),nullable=False),sa.Column("state",sa.String(32),nullable=False),sa.Column("manifest_ref",sa.String(500)),sa.Column("rework_task_id",sa.String(64)),sa.Column("created_at",sa.DateTime(timezone=True)),sa.Column("updated_at",sa.DateTime(timezone=True)),sa.UniqueConstraint("task_id","version_id",name="uq_review_version"))
    op.create_table("verdicts",sa.Column("id",sa.String(32),primary_key=True),sa.Column("review_task_id",sa.String(32),sa.ForeignKey("review_tasks.id"),nullable=False),sa.Column("version_id",sa.String(64),nullable=False),sa.Column("source_sha",sa.String(64),nullable=False),sa.Column("reviewer",sa.String(100),nullable=False),sa.Column("verdict",sa.String(32),nullable=False),sa.Column("findings",sa.JSON),sa.Column("evidence_refs",sa.JSON),sa.Column("spec_version",sa.String(32)),sa.Column("created_at",sa.DateTime(timezone=True)),sa.UniqueConstraint("review_task_id"))
def downgrade():
    op.drop_table("verdicts"); op.drop_table("review_tasks")
