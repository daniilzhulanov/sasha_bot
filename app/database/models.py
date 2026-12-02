from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.engine import Base


def utcnow_naive() -> datetime:
    """Return current UTC datetime without tzinfo for consistent SQLite/Postgres storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[Optional[int]] = mapped_column(BigInteger, unique=True, index=True, nullable=True)
    invite_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    board_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Moscow", nullable=False)
    lesson_balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lesson_price: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)

    schedule_rules: Mapped[list["ScheduleRule"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    lessons: Mapped[list["Lesson"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )


class ScheduleRule(Base):
    __tablename__ = "schedule_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    recurrence_type: Mapped[str] = mapped_column(String(32), nullable=False)  # weekly | biweekly | every_n_days
    weekdays: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)  # e.g. "0,2,4"
    interval_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    start_time: Mapped[str] = mapped_column(String(5), nullable=False)  # "HH:MM" in tutor tz
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)

    student: Mapped["Student"] = relationship(back_populates="schedule_rules")
    lessons: Mapped[list["Lesson"]] = relationship(back_populates="rule")


class Lesson(Base):
    __tablename__ = "lessons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    rule_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("schedule_rules.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_at: Mapped[datetime] = mapped_column(DateTime, index=True, nullable=False)  # UTC naive
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="planned", nullable=False
    )  # planned | paused | completed | cancelled | rescheduled
    topic: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    custom_board_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    student_reminded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    payment_reminded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    tutor_reminded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    post_lesson_prompt_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    post_lesson_reminded_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)

    student: Mapped["Student"] = relationship(back_populates="lessons")
    rule: Mapped[Optional["ScheduleRule"]] = relationship(back_populates="lessons")


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    lesson_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True
    )
    tx_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # payment | lesson_deduction | manual_adjustment
    lessons_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)

    student: Mapped["Student"] = relationship(back_populates="transactions")


class TutorSettings(Base):
    __tablename__ = "tutor_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    payment_details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reminder_minutes_before: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    post_lesson_remind_interval_minutes: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    auto_payment_reminder_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    daily_summary_time: Mapped[str] = mapped_column(String(5), default="08:30", server_default="08:30", nullable=False)


class Vacation(Base):
    __tablename__ = "vacations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[Optional[int]] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)


class DailySummaryDelivery(Base):
    __tablename__ = "daily_summary_deliveries"

    tutor_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)

