"""Vacations, payment reminders and daily summary delivery tracking."""
import sqlalchemy as sa
from alembic import op

revision = "0002_vacations_notifications"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("lessons", sa.Column("payment_reminded_at", sa.DateTime(), nullable=True))
    op.create_table(
        "vacations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
    )
    op.create_table(
        "daily_summary_deliveries",
        sa.Column("tutor_id", sa.BigInteger(), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
    )


def downgrade():
    op.drop_table("daily_summary_deliveries")
    op.drop_table("vacations")
    op.drop_column("lessons", "payment_reminded_at")
