from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.engine import Base, create_engine, create_session_factory
from app.database.models import Lesson, ScheduleRule
from app.database.repo import create_student, get_tutor_statistics
from app.services.billing import add_payment, adjust_balance, format_lessons_word
from app.utils.time import parse_timezone_input
from app.services.schedule import (
    cancel_lesson,
    complete_lesson,
    generate_lessons_for_rule,
    reschedule_lesson,
)


@pytest_asyncio.fixture
async def session(tmp_path: Path) -> AsyncSession:
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = create_session_factory(engine)
    async with factory() as sess:
        yield sess
    await engine.dispose()


def test_format_lessons_word() -> None:
    assert format_lessons_word(1) == "1 урок"
    assert format_lessons_word(2) == "2 урока"
    assert format_lessons_word(5) == "5 уроков"
    assert format_lessons_word(11) == "11 уроков"
    assert format_lessons_word(21) == "21 урок"
    assert format_lessons_word(-1) == "-1 урок"


@pytest.mark.asyncio
async def test_billing_and_lesson_lifecycle(session: AsyncSession) -> None:
    student = await create_student(session, full_name="Анна", board_url="https://miro.com/app/board/123")
    await add_payment(session, student, lessons_count=4, amount=6000, comment="Абонемент")
    assert student.lesson_balance == 4

    lesson1 = Lesson(
        student_id=student.id,
        scheduled_at=datetime(2026, 12, 10, 15, 0),
        duration_minutes=60,
        status="planned",
    )
    session.add(lesson1)
    await session.flush()

    await complete_lesson(session, lesson1, student, deduct=True)
    assert lesson1.status == "completed"
    assert student.lesson_balance == 3

    # Cancel without deduction
    lesson2 = Lesson(
        student_id=student.id,
        scheduled_at=datetime(2026, 12, 12, 15, 0),
        duration_minutes=60,
        status="planned",
    )
    session.add(lesson2)
    await session.flush()

    await cancel_lesson(session, lesson2, student, deduct=False)
    assert lesson2.status == "cancelled"
    assert student.lesson_balance == 3

    # Reschedule with deduction
    lesson3 = Lesson(
        student_id=student.id,
        scheduled_at=datetime(2026, 12, 14, 15, 0),
        duration_minutes=60,
        status="planned",
    )
    session.add(lesson3)
    await session.flush()

    new_lesson = await reschedule_lesson(
        session,
        lesson3,
        student,
        new_scheduled_at_utc=datetime(2026, 12, 15, 16, 0),
        deduct=True,
    )
    assert lesson3.status == "rescheduled"
    assert new_lesson.status == "planned"
    assert new_lesson.scheduled_at == datetime(2026, 12, 15, 16, 0)
    assert student.lesson_balance == 2

    await adjust_balance(session, student, -1, comment="Корректировка")
    assert student.lesson_balance == 1

    stats = await get_tutor_statistics(session)
    assert stats["completed"] == 1
    assert stats["cancelled"] == 1
    assert stats["rescheduled"] == 1
    assert stats["planned_upcoming"] == 1
    assert stats["pay_count"] == 1
    assert stats["pay_lessons"] == 4
    assert stats["pay_amount"] == 6000
    assert stats["ded_count"] == 2
    assert stats["adj_count"] == 1
    assert stats["active_students"] == 1
    assert stats["total_balance"] == 1


@pytest.mark.asyncio
async def test_weekly_rule_generation_no_duplicates(session: AsyncSession) -> None:
    student = await create_student(session, full_name="Иван")
    today = date.today()
    rule = ScheduleRule(
        student_id=student.id,
        recurrence_type="weekly",
        weekdays="0,1,2,3,4,5,6",
        start_time="23:59",
        duration_minutes=60,
        start_date=today,
        end_date=today + timedelta(days=5),
        is_active=True,
    )
    session.add(rule)
    await session.flush()

    created_first = await generate_lessons_for_rule(session, rule, "Europe/Moscow", horizon_days=10)
    assert len(created_first) >= 5

    created_second = await generate_lessons_for_rule(session, rule, "Europe/Moscow", horizon_days=10)
    assert len(created_second) == 0


def test_parse_timezone_input() -> None:
    assert parse_timezone_input("МСК") == "Europe/Moscow"
    assert parse_timezone_input("МСК+2") == "Etc/GMT-5"
    assert parse_timezone_input("UTC+4") == "Etc/GMT-4"
    assert parse_timezone_input("Europe/Warsaw") == "Europe/Warsaw"


def test_alembic_upgrade_head(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "alembic_test.db"
    monkeypatch.setenv("BOT_TOKEN", "test:token")
    monkeypatch.setenv("TUTOR_IDS", "123")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    assert db_file.exists()

