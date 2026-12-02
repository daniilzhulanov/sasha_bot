from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.models import Lesson, ScheduleRule, Student, Transaction, TutorSettings


async def get_or_create_tutor_settings(session: AsyncSession) -> TutorSettings:
    settings = await session.get(TutorSettings, 1)
    if settings is None:
        settings = TutorSettings(id=1)
        session.add(settings)
        await session.flush()
    return settings


async def create_student(
    session: AsyncSession,
    full_name: str,
    subject: Optional[str] = None,
    board_url: Optional[str] = None,
    timezone_name: str = "Europe/Moscow",
    lesson_price: Optional[int] = None,
) -> Student:
    student = Student(
        invite_token=secrets.token_urlsafe(10),
        full_name=full_name,
        subject=subject,
        board_url=board_url,
        timezone=timezone_name,
        lesson_price=lesson_price,
    )
    session.add(student)
    await session.flush()
    return student


async def get_student_by_id(session: AsyncSession, student_id: int) -> Optional[Student]:
    return await session.get(Student, student_id)


async def get_student_by_tg_id(session: AsyncSession, telegram_id: int) -> Optional[Student]:
    stmt = select(Student).where(Student.telegram_id == telegram_id, Student.is_archived.is_(False))
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_student_by_invite(session: AsyncSession, token: str) -> Optional[Student]:
    stmt = select(Student).where(Student.invite_token == token)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_students(session: AsyncSession, archived: bool = False) -> list[Student]:
    stmt = (
        select(Student)
        .where(Student.is_archived.is_(archived))
        .order_by(Student.full_name.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_low_balance_students(session: AsyncSession, threshold: int = 1) -> list[Student]:
    stmt = (
        select(Student)
        .where(Student.is_archived.is_(False), Student.lesson_balance <= threshold)
        .order_by(Student.lesson_balance.asc(), Student.full_name.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_lesson_by_id(session: AsyncSession, lesson_id: int) -> Optional[Lesson]:
    stmt = select(Lesson).options(selectinload(Lesson.student)).where(Lesson.id == lesson_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_lessons_in_range(
    session: AsyncSession,
    start_utc: datetime,
    end_utc: datetime,
    student_id: Optional[int] = None,
    statuses: Sequence[str] = ("planned",),
) -> list[Lesson]:
    stmt = (
        select(Lesson)
        .options(selectinload(Lesson.student))
        .where(
            Lesson.scheduled_at >= start_utc,
            Lesson.scheduled_at < end_utc,
            Lesson.status.in_(statuses),
        )
        .order_by(Lesson.scheduled_at.asc())
    )
    if student_id is not None:
        stmt = stmt.where(Lesson.student_id == student_id)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_upcoming_lessons_for_student(
    session: AsyncSession,
    student_id: int,
    limit: int = 15,
) -> list[Lesson]:
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    stmt = (
        select(Lesson)
        .where(
            Lesson.student_id == student_id,
            Lesson.status == "planned",
            Lesson.scheduled_at >= now_utc,
        )
        .order_by(Lesson.scheduled_at.asc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_student_transactions(
    session: AsyncSession,
    student_id: int,
    limit: int = 20,
) -> list[Transaction]:
    stmt = (
        select(Transaction)
        .where(Transaction.student_id == student_id)
        .order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_student_rules(session: AsyncSession, student_id: int) -> list[ScheduleRule]:
    stmt = (
        select(ScheduleRule)
        .where(ScheduleRule.student_id == student_id, ScheduleRule.is_active.is_(True))
        .order_by(ScheduleRule.id.desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def deactivate_rule_and_future_lessons(session: AsyncSession, rule_id: int) -> int:
    rule = await session.get(ScheduleRule, rule_id)
    if rule is None:
        return 0
    rule.is_active = False
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    stmt = select(Lesson).where(
        Lesson.rule_id == rule_id,
        Lesson.status == "planned",
        Lesson.scheduled_at >= now_utc,
    )
    result = await session.execute(stmt)
    lessons = result.scalars().all()
    for lesson in lessons:
        lesson.status = "cancelled"
    await session.flush()
    return len(lessons)

