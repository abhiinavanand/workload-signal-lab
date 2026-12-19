"""Add local authentication, audit, retention and notification state."""
import sqlalchemy as sa

from alembic import op

revision = "009"
down_revision = "008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("auth_state", sa.Column("id", sa.Integer, primary_key=True))
    op.execute("INSERT INTO auth_state (id) VALUES (1)")
    op.create_table("app_users", sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", sa.String(16), nullable=False), sa.Column("created_at", sa.Float, nullable=False))
    op.create_table("user_sessions", sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("app_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("csrf_hash", sa.String(64), nullable=False), sa.Column("expires_at", sa.Float, nullable=False))
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])
    op.create_table("login_limits", sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("failures", sa.Integer, nullable=False), sa.Column("window_start", sa.Float, nullable=False))
    op.create_table("audit_logs", sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("actor", sa.String(64), nullable=False), sa.Column("action", sa.String(100), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False), sa.Column("timestamp", sa.Float, nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False))
    op.create_index("ix_audit_logs_timestamp", "audit_logs", ["timestamp"])
    op.create_table("retention_config", sa.Column("id", sa.Integer, primary_key=True),
        *[sa.Column(n, sa.Integer, nullable=False) for n in
          ("observation_days", "ranking_days", "delivery_days", "audit_days")])
    op.execute("INSERT INTO retention_config (id, observation_days, ranking_days, delivery_days, audit_days) "
               "VALUES (1, 0, 0, 30, 90)")
    op.create_table("notification_rules", sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("channel", sa.String(16), nullable=False), sa.Column("destination", sa.String(128), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False), sa.Column("cooldown", sa.Integer, nullable=False))
    op.create_table("notification_cursors", sa.Column("incident_id", sa.String(36), primary_key=True),
        sa.Column("severity", sa.Float, nullable=False), sa.Column("root", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False), sa.Column("last_events", sa.JSON, nullable=False))
    op.create_table("notification_deliveries", sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("rule_id", sa.String(36), nullable=False), sa.Column("event_key", sa.String(128), nullable=False),
        sa.Column("incident_id", sa.String(36), nullable=False), sa.Column("payload", sa.JSON, nullable=False),
        sa.Column("status", sa.String(16), nullable=False), sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("next_attempt", sa.Float, nullable=False), sa.Column("created_at", sa.Float, nullable=False),
        sa.Column("error", sa.Text, nullable=False), sa.UniqueConstraint("rule_id", "event_key"))
    for col in ("rule_id", "status", "next_attempt"):
        op.create_index("ix_notification_deliveries_" + col, "notification_deliveries", [col])


def downgrade():
    for table in ("notification_deliveries", "notification_cursors", "notification_rules",
                  "retention_config", "audit_logs", "login_limits", "user_sessions", "app_users", "auth_state"):
        op.drop_table(table)
