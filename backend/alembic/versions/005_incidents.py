"""Add monitoring and incident persistence."""
import sqlalchemy as sa

from alembic import op

revision = "005"
down_revision = "004"


def upgrade():
    op.create_table("monitoring_config",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("interval", sa.Integer, nullable=False),
        sa.Column("namespaces", sa.JSON, nullable=False),
        sa.Column("recovery_count", sa.Integer, nullable=False),
        sa.Column("retention_days", sa.Integer, nullable=False),
        sa.Column("last_success", sa.Float),
        sa.Column("last_error", sa.String(512)),
        sa.Column("snapshot", sa.JSON, nullable=False))
    op.create_table("incidents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("context", sa.String(255), nullable=False, index=True),
        sa.Column("namespace", sa.String(255), nullable=False, index=True),
        sa.Column("status", sa.String(32), nullable=False, index=True),
        sa.Column("detected_at", sa.Float, nullable=False),
        sa.Column("last_seen", sa.Float, nullable=False),
        sa.Column("recovery_at", sa.Float),
        sa.Column("resolved_at", sa.Float),
        sa.Column("healthy_count", sa.Integer, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False))
    for table, columns in [
        ("incident_observations", [sa.Column("evidence", sa.JSON, nullable=False)]),
        ("incident_rankings", [sa.Column("ranking", sa.JSON, nullable=False)]),
        ("incident_transitions", [sa.Column("previous", sa.String(32)),
          sa.Column("status", sa.String(32), nullable=False),
          sa.Column("reason", sa.String(255), nullable=False)]),
    ]:
        op.create_table(table, sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("incident_id", sa.String(36), sa.ForeignKey("incidents.id", ondelete="CASCADE"),
                      nullable=False, index=True),
            sa.Column("timestamp", sa.Float, nullable=False), *columns)


def downgrade():
    for table in ("incident_transitions", "incident_rankings", "incident_observations",
                  "incidents", "monitoring_config"):
        op.drop_table(table)
