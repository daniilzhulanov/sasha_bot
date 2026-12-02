from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.database.models import Lesson, ScheduleRule, Student, Vacation
from app.services.availability import ensure_available, is_paused, student_vacations
from app.services.schedule import generate_lessons_for_rule
from app.utils.time import to_utc_naive


async def add_vacation(session, student_id, start, end, tz):
    if end < start:
        raise ValueError("End date precedes start date")
    vacation = Vacation(student_id=student_id, start_date=start, end_date=end)
    session.add(vacation)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    stmt = select(Lesson).where(
        Lesson.status == "planned",
        Lesson.scheduled_at >= max(now, to_utc_naive(datetime.combine(start, datetime.min.time()), tz)),
        Lesson.scheduled_at < to_utc_naive(datetime.combine(end + timedelta(days=1), datetime.min.time()), tz),
    )
    if student_id is not None:
        stmt = stmt.where(Lesson.student_id == student_id)
    lessons = (await session.scalars(stmt)).all()
    for lesson in lessons:
        lesson.status = "paused"
    await session.flush()
    return len(lessons)


async def remove_vacation(session, vacation, tz):
    student_id = vacation.student_id
    await session.delete(vacation)
    await session.flush()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    stmt = select(Lesson).where(
        Lesson.status == "paused", Lesson.scheduled_at > now,
    )
    if student_id is not None:
        stmt = stmt.where(Lesson.student_id == student_id)
    lessons = (await session.scalars(stmt)).all()
    for lesson in lessons:
        if is_paused(await student_vacations(session, lesson.student_id), lesson.scheduled_at, tz):
            continue
        if lesson.rule_id:
            rule = await session.get(ScheduleRule, lesson.rule_id)
            if not rule or not rule.is_active:
                continue
        await ensure_available(session, lesson.student_id, lesson.scheduled_at, lesson.duration_minutes, tz)
        lesson.status = "planned"
    await session.flush()
    # Dates skipped during generation can now be populated again.
    rules_stmt = select(ScheduleRule).join(Student).where(
        ScheduleRule.is_active.is_(True), Student.is_archived.is_(False),
    )
    if student_id is not None:
        rules_stmt = rules_stmt.where(ScheduleRule.student_id == student_id)
    for rule in (await session.scalars(rules_stmt)).all():
        await generate_lessons_for_rule(session, rule, tz, check_conflicts=True)
