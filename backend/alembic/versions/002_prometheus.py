import sqlalchemy as sa

from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.create_table(
        "prometheus_config",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("endpoint", sa.String(512), nullable=False),
    )


def downgrade():
    op.drop_table("prometheus_config")
