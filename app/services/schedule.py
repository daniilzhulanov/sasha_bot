from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Lesson, ScheduleRule, Student
from app.services.billing import deduct_lesson
from app.services.availability import ensure_available, student_vacations, is_paused
from app.utils.time import parse_hhmm, to_utc_naive


def _rule_matches_date(rule: ScheduleRule, candidate: date) -> bool:
    if candidate < rule.start_date:
        return False
    if rule.end_date is not None and candidate > rule.end_date:
        return False

    if rule.recurrence_type == "weekly":
        if not rule.weekdays:
            return False
        allowed = {int(x) for x in rule.weekdays.split(",") if x.strip() != ""}
        return candidate.weekday() in allowed

    if rule.recurrence_type == "biweekly":
        if not rule.weekdays:
            return False
        allowed = {int(x) for x in rule.weekdays.split(",") if x.strip() != ""}
        if candidate.weekday() not in allowed:
            return False
        # Align week parity to Monday of start_date's week
        start_monday = rule.start_date - timedelta(days=rule.start_date.weekday())
        cand_monday = candidate - timedelta(days=candidate.weekday())
        weeks_diff = (cand_monday - start_monday).days // 7
        return weeks_diff % 2 == 0

    if rule.recurrence_type == "every_n_days":
        step = rule.interval_days or 1
        return (candidate - rule.start_date).days % step == 0

    return False


async def generate_lessons_for_rule(
    session: AsyncSession,
    rule: ScheduleRule,
    tutor_tz: str,
    horizon_days: int = 180,
    check_conflicts: bool = False,
) -> list[Lesson]:
    """Generate upcoming planned lessons for an active schedule rule without duplicates."""
    if not rule.is_active:
        return []

    tz = ZoneInfo(tutor_tz)
    today_local = datetime.now(tz).date()
    start_from = max(rule.start_date, today_local)
    end_at = today_local + timedelta(days=horizon_days)
    if rule.end_date is not None:
        end_at = min(end_at, rule.end_date)

    if start_from > end_at:
        return []

    t_start = parse_hhmm(rule.start_time)

    # Fetch existing lessons for this rule to avoid duplicates
    existing_stmt = select(Lesson.scheduled_at).where(Lesson.rule_id == rule.id)
    existing_result = await session.execute(existing_stmt)
    existing_times = {row[0] for row in existing_result.all()}

    created: list[Lesson] = []
    vacations = await student_vacations(session, rule.student_id)
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    current = start_from
    while current <= end_at:
        if _rule_matches_date(rule, current):
            local_dt = datetime.combine(current, t_start)
            utc_dt = to_utc_naive(local_dt, tutor_tz)
            if is_paused(vacations, utc_dt, tutor_tz):
                current += timedelta(days=1)
                continue
            # Only create future lessons (or today's lessons not yet in the past)
            if utc_dt >= now_utc - timedelta(minutes=5) and utc_dt not in existing_times:
                if check_conflicts:
                    await ensure_available(session, rule.student_id, utc_dt, rule.duration_minutes, tutor_tz)
                lesson = Lesson(
                    student_id=rule.student_id,
                    rule_id=rule.id,
                    scheduled_at=utc_dt,
                    duration_minutes=rule.duration_minutes,
                    status="planned",
                )
                session.add(lesson)
                created.append(lesson)
                existing_times.add(utc_dt)
        current += timedelta(days=1)

    if created:
        await session.flush()
    return created


async def sync_all_active_rules(
    session: AsyncSession,
    tutor_tz: str,
    horizon_days: int = 180,
) -> int:
    """Ensure all active recurring rules have lessons generated for the next `horizon_days`."""
    stmt = (
        select(ScheduleRule)
        .join(Student, ScheduleRule.student_id == Student.id)
        .where(ScheduleRule.is_active.is_(True), Student.is_archived.is_(False))
    )
    result = await session.execute(stmt)
    rules = result.scalars().all()
    total = 0
    for rule in rules:
        created = await generate_lessons_for_rule(session, rule, tutor_tz, horizon_days=horizon_days)
        total += len(created)
    return total


async def complete_lesson(
    session: AsyncSession,
    lesson: Lesson,
    student: Student,
    deduct: bool = True,
) -> None:
    """Mark lesson as completed and optionally deduct 1 lesson."""
    lesson.status = "completed"
    if deduct:
        await deduct_lesson(session, student, lesson, comment="Проведён урок")


async def cancel_lesson(
    session: AsyncSession,
    lesson: Lesson,
    student: Student,
    deduct: bool = False,
) -> None:
    """Cancel a lesson and optionally deduct 1 lesson from student's balance."""
    lesson.status = "cancelled"
    if deduct:
        await deduct_lesson(session, student, lesson, comment="Списание при отмене урока")


async def reschedule_lesson(
    session: AsyncSession,
    lesson: Lesson,
    student: Student,
    new_scheduled_at_utc: datetime,
    deduct: bool = False,
    tutor_tz: str = "Europe/Moscow",
) -> Lesson:
    """Mark old lesson as rescheduled, optionally deduct, and create a new planned lesson."""
    await ensure_available(session, lesson.student_id, new_scheduled_at_utc, lesson.duration_minutes, tutor_tz, lesson.id)
    lesson.status = "rescheduled"
    if deduct:
        await deduct_lesson(session, student, lesson, comment="Списание при переносе урока")

    new_lesson = Lesson(
        student_id=lesson.student_id,
        rule_id=lesson.rule_id,
        scheduled_at=new_scheduled_at_utc,
        duration_minutes=lesson.duration_minutes,
        status="planned",
        topic=lesson.topic,
        custom_board_url=lesson.custom_board_url,
    )
    session.add(new_lesson)
    await session.flush()
    return new_lesson


async def update_rule_and_regenerate(
    session: AsyncSession,
    rule: ScheduleRule,
    tutor_tz: str,
    new_weekdays: str | None = None,
    new_start_time: str | None = None,
    horizon_days: int = 180,
) -> list[Lesson]:
    """Update a recurring rule's weekday/time and regenerate all future planned lessons."""
    if new_weekdays is not None:
        rule.weekdays = new_weekdays
    if new_start_time is not None:
        rule.start_time = new_start_time

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    await session.execute(
        delete(Lesson).where(
            Lesson.rule_id == rule.id,
            Lesson.status.in_(("planned", "paused")),
            Lesson.scheduled_at >= now_utc,
        )
    )
    await session.flush()
    return await generate_lessons_for_rule(session, rule, tutor_tz, horizon_days=horizon_days, check_conflicts=True)

