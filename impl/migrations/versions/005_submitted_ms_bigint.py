"""adapter_turns.submitted_ms -> BigInteger (M2-1D-C R2)

Millisecond epoch values (~1.8e12) overflow PostgreSQL INTEGER
(max ~2.1e9). SQLite's flexible typing hid this; the R2 PostgreSQL
turn-isolation test exposed it on the first real PG insert.

Revision ID: 005
Revises: 004
"""
from alembic import op
import sqlalchemy as sa

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None

def upgrade():
    op.alter_column("adapter_turns", "submitted_ms", type_=sa.BigInteger(), existing_nullable=False)

def downgrade():
    op.alter_column("adapter_turns", "submitted_ms", type_=sa.Integer(), existing_nullable=False)
