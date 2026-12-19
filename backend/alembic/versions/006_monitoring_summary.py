"""Store the latest monitoring cycle's coverage and RCA status."""
import sqlalchemy as sa

from alembic import op

revision = "006"
down_revision = "005"


def upgrade():
    op.add_column("monitoring_config", sa.Column("cycle_summary", sa.JSON(),
                  nullable=False, server_default=sa.text("'{}'")))


def downgrade():
    op.drop_column("monitoring_config", "cycle_summary")
