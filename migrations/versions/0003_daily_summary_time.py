"""Configurable daily summary time in Moscow timezone."""
import sqlalchemy as sa
from alembic import op

revision = "0003_daily_summary_time"
down_revision = "0002_vacations_notifications"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tutor_settings", sa.Column("daily_summary_time", sa.String(5), nullable=False, server_default="08:30"))


def downgrade():
    op.drop_column("tutor_settings", "daily_summary_time")
