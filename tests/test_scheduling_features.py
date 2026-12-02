from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from contextlib import asynccontextmanager, closing
import sqlite3

import pytest
from sqlalchemy import select

from test_core import session
from app.database.models import Lesson, ScheduleRule, Vacation, Transaction, DailySummaryDelivery
from app.database.repo import create_student, get_or_create_tutor_settings
from app.services.availability import ensure_available, ScheduleUnavailable
from app.services.schedule import generate_lessons_for_rule, reschedule_lesson, update_rule_and_regenerate
from app.services.vacations import add_vacation, remove_vacation
from app.services.notifications import send_day_before_payment_reminders, send_daily_summary
from app.services.backup import create_sqlite_backup, send_database_backup, BACKUP_RECIPIENT
from app.handlers.tutor.stats import get_student_statistics
from app.middlewares.db import DbAndRoleMiddleware


def future():
    return (datetime.now(timezone.utc) + timedelta(days=2)).replace(tzinfo=None, hour=12, minute=0, second=0, microsecond=0)


@pytest.mark.asyncio
async def test_partial_overlap_and_adjacent_lesson(session):
    first = await create_student(session, full_name="First")
    second = await create_student(session, full_name="Second")
    start = future()
    lesson = Lesson(student_id=first.id, scheduled_at=start, duration_minutes=90, status="planned")
    session.add(lesson)
    await session.flush()
    with pytest.raises(ScheduleUnavailable):
        await ensure_available(session, second.id, start + timedelta(minutes=60), 60, "UTC")
    with pytest.raises(ScheduleUnavailable):
        await ensure_available(session, second.id, start - timedelta(minutes=30), 60, "UTC")
    await ensure_available(session, second.id, start + timedelta(minutes=90), 60, "UTC")
    await ensure_available(session, first.id, start, 90, "UTC", lesson.id)
    lesson.status = "cancelled"
    await ensure_available(session, second.id, start, 60, "UTC")


@pytest.mark.asyncio
async def test_reschedule_conflict_does_not_deduct(session):
    first = await create_student(session, full_name="First")
    second = await create_student(session, full_name="Second")
    start = future()
    old = Lesson(student_id=first.id, scheduled_at=start, duration_minutes=60, status="planned")
    session.add_all([old, Lesson(student_id=second.id, scheduled_at=start + timedelta(hours=2), duration_minutes=60, status="planned")])
    await session.flush()
    with pytest.raises(ScheduleUnavailable):
        await reschedule_lesson(session, old, first, start + timedelta(hours=2), deduct=True)
    assert old.status == "planned"
    assert first.lesson_balance == 0


@pytest.mark.asyncio
async def test_vacation_overlaps_generation_and_removal(session):
    student = await create_student(session, full_name="First")
    day = future().date()
    rule = ScheduleRule(student_id=student.id, recurrence_type="weekly", weekdays="0,1,2,3,4,5,6", start_time="12:00", start_date=day, end_date=day + timedelta(days=3), is_active=True)
    session.add(rule)
    await session.flush()
    lessons = await generate_lessons_for_rule(session, rule, "UTC")
    assert len(lessons) == 4
    await add_vacation(session, student.id, day, day + timedelta(days=1), "UTC")
    await add_vacation(session, None, day + timedelta(days=1), day + timedelta(days=2), "UTC")
    assert [l.status for l in lessons] == ["paused", "paused", "paused", "planned"]
    assert rule.is_active and student.lesson_balance == 0
    assert await generate_lessons_for_rule(session, rule, "UTC") == []
    vacations = (await session.scalars(select(Vacation).order_by(Vacation.id))).all()
    await remove_vacation(session, vacations[0], "UTC")
    assert [l.status for l in lessons] == ["planned", "paused", "paused", "planned"]
    await remove_vacation(session, vacations[1], "UTC")
    assert all(l.status == "planned" for l in lessons)


@pytest.mark.asyncio
async def test_rule_generation_skips_vacation_and_blocks_conflict(session):
    student = await create_student(session, full_name="First")
    other = await create_student(session, full_name="Other")
    day = future().date()
    await add_vacation(session, None, day, day, "UTC")
    rule = ScheduleRule(student_id=student.id, recurrence_type="weekly", weekdays="0,1,2,3,4,5,6", start_time="12:00", start_date=day, end_date=day + timedelta(days=1), is_active=True)
    session.add(rule)
    await session.flush()
    lessons = await generate_lessons_for_rule(session, rule, "UTC", check_conflicts=True)
    assert len(lessons) == 1 and lessons[0].scheduled_at.date() == day + timedelta(days=1)
    session.add(Lesson(student_id=other.id, scheduled_at=lessons[0].scheduled_at + timedelta(hours=2), duration_minutes=60, status="planned"))
    await session.flush()
    with pytest.raises(ScheduleUnavailable):
        async with session.begin_nested():
            await update_rule_and_regenerate(session, rule, "UTC", new_start_time="14:00")
    await session.refresh(rule)
    assert rule.start_time == "12:00"
    assert len((await session.scalars(select(Lesson).where(Lesson.rule_id == rule.id))).all()) == 1


@pytest.mark.asyncio
async def test_payment_reminder_next_only_retry_and_deduplicate(session):
    student = await create_student(session, full_name="First")
    student.telegram_id = 123
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    first = Lesson(student_id=student.id, scheduled_at=now + timedelta(hours=24), status="planned")
    second = Lesson(student_id=student.id, scheduled_at=now + timedelta(hours=24, minutes=1), status="planned")
    session.add_all([first, second])
    await session.flush()
    cfg = await get_or_create_tutor_settings(session)
    bot = AsyncMock()
    bot.send_message.side_effect = RuntimeError("network")
    await send_day_before_payment_reminders(bot, session, cfg, now)
    assert first.payment_reminded_at is None
    bot.send_message.side_effect = None
    bot.reset_mock()
    await send_day_before_payment_reminders(bot, session, cfg, now)
    await send_day_before_payment_reminders(bot, session, cfg, now + timedelta(minutes=2))
    assert bot.send_message.await_count == 1
    assert first.payment_reminded_at == now and second.payment_reminded_at is None


@pytest.mark.asyncio
async def test_daily_summary_moscow_time_and_per_recipient_retry(session):
    student = await create_student(session, full_name="Name <test>")
    student.lesson_balance = 3
    now = future().replace(hour=5, minute=29)
    session.add(Lesson(student_id=student.id, scheduled_at=now + timedelta(hours=5), status="planned"))
    await session.flush()
    bot = AsyncMock()
    settings = SimpleNamespace(tutor_ids=[1, 2])
    await send_daily_summary(bot, session, settings, now)
    bot.send_message.assert_not_called()
    bot.send_message.side_effect = [None, RuntimeError("network")]
    await send_daily_summary(bot, session, settings, now + timedelta(minutes=1))
    bot.send_message.side_effect = None
    await send_daily_summary(bot, session, settings, now + timedelta(minutes=2))
    assert bot.send_message.await_count == 3
    assert bot.send_message.call_args.args[0] == 2
    assert "Name <test>" in bot.send_message.call_args.args[1]
    assert "3" in bot.send_message.call_args.args[1]
    assert len((await session.scalars(select(DailySummaryDelivery))).all()) == 2


@pytest.mark.asyncio
async def test_custom_summary_time_applies_without_restart_and_no_duplicates(session):
    cfg = await get_or_create_tutor_settings(session)
    assert cfg.daily_summary_time == "08:30"
    cfg.daily_summary_time = "10:15"
    await session.commit()
    bot = AsyncMock()
    settings = SimpleNamespace(tutor_ids=[1])
    now = future().replace(hour=7, minute=14)
    await send_daily_summary(bot, session, settings, now)
    bot.send_message.assert_not_called()
    await send_daily_summary(bot, session, settings, now + timedelta(minutes=1))
    bot.send_message.assert_awaited_once()
    cfg.daily_summary_time = "12:00"
    await session.commit()
    await send_daily_summary(bot, session, settings, now.replace(hour=9, minute=0))
    bot.send_message.assert_awaited_once()
    cfg.daily_summary_time = "00:00"
    await session.commit()
    await send_daily_summary(bot, session, settings, now.replace(hour=21, minute=0))
    assert bot.send_message.await_count == 2


@pytest.mark.asyncio
async def test_summary_time_input_validation_and_persistence(session):
    from app.handlers.tutor.settings import set_summary_time_save, _format_settings_text

    state = AsyncMock()
    message = SimpleNamespace(text="24:60", answer=AsyncMock())
    cfg = await get_or_create_tutor_settings(session)
    await set_summary_time_save(message, state, session)
    assert cfg.daily_summary_time == "08:30"
    state.clear.assert_not_called()
    message.text = "23:59"
    await set_summary_time_save(message, state, session)
    await session.commit()
    await session.refresh(cfg)
    assert cfg.daily_summary_time == "23:59"
    assert "23:59" in _format_settings_text(None, 60, True, cfg.daily_summary_time)
    state.clear.assert_awaited_once()


@pytest.mark.asyncio
async def test_student_statistics_isolated_and_pause_excluded(session):
    student = await create_student(session, full_name="First")
    other = await create_student(session, full_name="Other")
    for status in ("completed", "cancelled", "rescheduled", "paused"):
        session.add(Lesson(student_id=student.id, scheduled_at=future(), status=status))
    session.add_all([
        Transaction(student_id=student.id, tx_type="payment", lessons_delta=4, amount=120),
        Transaction(student_id=student.id, tx_type="manual_adjustment", lessons_delta=1, amount=999),
        Transaction(student_id=other.id, tx_type="payment", lessons_delta=4, amount=500),
    ])
    assert await get_student_statistics(session, student.id) == dict(completed=1, cancelled=1, rescheduled=1, amount=120)


@pytest.mark.asyncio
async def test_backup_includes_wal_and_uses_fixed_recipient(tmp_path):
    source = tmp_path / "source.db"
    destination = tmp_path / "copy.db"
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE sample (value TEXT)")
        conn.execute("INSERT INTO sample VALUES ('saved')")
        conn.commit()
        create_sqlite_backup(source, destination)
        with closing(sqlite3.connect(destination)) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert backup.execute("SELECT value FROM sample").fetchone()[0] == "saved"
        bot = AsyncMock()
        await send_database_backup(bot, f"sqlite+aiosqlite:///{source.as_posix()}")
        assert bot.send_document.call_args.args[0] == BACKUP_RECIPIENT == 639361228
        assert bot.send_document.call_args.args[1].filename == "bot.db"


@pytest.mark.asyncio
async def test_conflict_middleware_rolls_back_whole_change(session):
    student = await create_student(session, full_name="First")
    student_id = student.id
    await session.commit()

    @asynccontextmanager
    async def factory():
        yield session

    async def handler(event, data):
        session.add(Lesson(student_id=student_id, scheduled_at=future(), status="planned"))
        await session.flush()
        raise ScheduleUnavailable("Conflict")

    message = AsyncMock()
    callback = SimpleNamespace(message=message, answer=AsyncMock())
    event = SimpleNamespace(message=None, callback_query=callback)
    state = AsyncMock()
    middleware = DbAndRoleMiddleware(factory, SimpleNamespace(tutor_ids=[]))
    await middleware(handler, event, {"state": state})
    assert (await session.scalars(select(Lesson))).all() == []
    state.clear.assert_awaited_once()
    message.answer.assert_awaited_once()
    assert "Conflict" in message.answer.call_args.args[0]


def test_upgrade_preserves_existing_records(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    path = tmp_path / "existing.db"
    monkeypatch.setenv("BOT_TOKEN", "test:token")
    monkeypatch.setenv("TUTOR_IDS", "123")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{path}")
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0001_initial")
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("INSERT INTO students (id, full_name, invite_token, created_at) VALUES (1, 'Existing', 'token', CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO lessons (student_id, scheduled_at, created_at) VALUES (1, '2030-01-01 12:00:00', CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO tutor_settings (id) VALUES (1)")
        conn.commit()
    command.upgrade(cfg, "head")
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT full_name FROM students").fetchone()[0] == "Existing"
        assert conn.execute("SELECT payment_reminded_at FROM lessons").fetchone()[0] is None
        assert conn.execute("SELECT count(*) FROM vacations").fetchone()[0] == 0
        assert conn.execute("SELECT daily_summary_time FROM tutor_settings WHERE id = 1").fetchone()[0] == "08:30"
