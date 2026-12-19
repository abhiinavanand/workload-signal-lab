"""Store experimental profile baselines separately from validated baselines."""
import sqlalchemy as sa

from alembic import op

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("profile_baselines",
        sa.Column("context", sa.String(255), primary_key=True),
        sa.Column("workload_uid", sa.String(64), primary_key=True),
        sa.Column("metric", sa.String(64), primary_key=True),
        sa.Column("profile", sa.String(32), primary_key=True),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("captured_at", sa.Float(), nullable=False))


def downgrade():
    op.drop_table("profile_baselines")
