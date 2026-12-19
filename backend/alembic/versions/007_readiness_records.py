"""Record baseline capture decisions and monitoring cycle lifetimes."""
import sqlalchemy as sa

from alembic import op

revision = "007"
down_revision = "006"


def upgrade():
    op.create_table("baseline_capture_attempts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("context", sa.String(255), nullable=False, index=True),
        sa.Column("workload_uid", sa.String(64), nullable=False, index=True),
        sa.Column("timestamp", sa.Float, nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(512), nullable=False),
        sa.Column("rejected_counts", sa.JSON, nullable=False))
    op.create_table("monitoring_cycles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("worker_id", sa.String(36), nullable=False),
        sa.Column("started_at", sa.Float, nullable=False, index=True),
        sa.Column("finished_at", sa.Float),
        sa.Column("elapsed_seconds", sa.Float),
        sa.Column("status", sa.String(32), nullable=False, index=True),
        sa.Column("context", sa.String(255)),
        sa.Column("error", sa.String(512)))


def downgrade():
    op.drop_table("monitoring_cycles")
    op.drop_table("baseline_capture_attempts")
