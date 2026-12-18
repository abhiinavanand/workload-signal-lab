import sqlalchemy as sa

from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.create_table(
        "tracing_config",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("endpoint", sa.String(512), nullable=False),
    )


def downgrade():
    op.drop_table("tracing_config")
