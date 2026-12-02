"""Initial schema.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-02 00:00:00

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "students",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("telegram_id", sa.BigInteger(), nullable=True),
        sa.Column("invite_token", sa.String(length=64), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("subject", sa.String(length=120), nullable=True),
        sa.Column("board_url", sa.String(length=500), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="Europe/Moscow"),
        sa.Column("lesson_balance", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lesson_price", sa.Integer(), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_students_invite_token", "students", ["invite_token"], unique=True)
    op.create_index("ix_students_telegram_id", "students", ["telegram_id"], unique=True)

    op.create_table(
        "tutor_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("payment_details", sa.Text(), nullable=True),
        sa.Column("reminder_minutes_before", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("post_lesson_remind_interval_minutes", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("auto_payment_reminder_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "schedule_rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("recurrence_type", sa.String(length=32), nullable=False),
        sa.Column("weekdays", sa.String(length=32), nullable=True),
        sa.Column("interval_days", sa.Integer(), nullable=True),
        sa.Column("start_time", sa.String(length=5), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "lessons",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.Integer(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="planned"),
        sa.Column("topic", sa.String(length=300), nullable=True),
        sa.Column("custom_board_url", sa.String(length=500), nullable=True),
        sa.Column("student_reminded_at", sa.DateTime(), nullable=True),
        sa.Column("tutor_reminded_at", sa.DateTime(), nullable=True),
        sa.Column("post_lesson_prompt_sent_at", sa.DateTime(), nullable=True),
        sa.Column("post_lesson_reminded_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["rule_id"], ["schedule_rules.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_lessons_scheduled_at", "lessons", ["scheduled_at"], unique=False)

    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("lesson_id", sa.Integer(), nullable=True),
        sa.Column("tx_type", sa.String(length=32), nullable=False),
        sa.Column("lessons_delta", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["lesson_id"], ["lessons.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("transactions")
    op.drop_index("ix_lessons_scheduled_at", table_name="lessons")
    op.drop_table("lessons")
    op.drop_table("schedule_rules")
    op.drop_table("tutor_settings")
    op.drop_index("ix_students_telegram_id", table_name="students")
    op.drop_index("ix_students_invite_token", table_name="students")
    op.drop_table("students")

