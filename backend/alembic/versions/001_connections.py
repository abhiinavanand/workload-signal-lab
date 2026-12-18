import sqlalchemy as sa

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.create_table("connections", sa.Column("context", sa.String(255), primary_key=True))


def downgrade():
    op.drop_table("connections")
