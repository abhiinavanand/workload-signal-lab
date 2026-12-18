import sqlalchemy as sa

from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    op.create_table(
        "baseline_summaries",
        sa.Column("context", sa.String(255), primary_key=True),
        sa.Column("workload_uid", sa.String(64), primary_key=True),
        sa.Column("metric", sa.String(64), primary_key=True),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("captured_at", sa.Float(), nullable=False),
    )


def downgrade():
    op.drop_table("baseline_summaries")
