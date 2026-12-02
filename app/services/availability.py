from datetime import timedelta
from html import escape

from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.database.models import Lesson, Vacation
from app.utils.time import format_dt, from_utc_naive


class ScheduleUnavailable(ValueError):
    """A user-facing schedule validation error; the transaction must roll back."""


async def student_vacations(session, student_id):
    return (await session.scalars(select(Vacation).where(
        or_(Vacation.student_id.is_(None), Vacation.student_id == student_id)
    ))).all()


def is_paused(vacations, scheduled_at, timezone):
    day = from_utc_naive(scheduled_at, timezone).date()
    return any(v.start_date <= day <= v.end_date for v in vacations)


async def ensure_available(session, student_id, start, duration, timezone, exclude_id=None):
    if is_paused(await student_vacations(session, student_id), start, timezone):
        raise ScheduleUnavailable("На выбранную дату действуют каникулы. Выберите другую дату или снимите паузу в настройках.")
    end = start + timedelta(minutes=duration)
    candidates = (await session.scalars(select(Lesson).options(selectinload(Lesson.student)).where(
        Lesson.status == "planned", Lesson.scheduled_at < end,
    ))).all()
    for other in candidates:
        if other.id == exclude_id:
            continue
        if other.scheduled_at + timedelta(minutes=other.duration_minutes) > start:
            raise ScheduleUnavailable(
                f"Время занято: {escape(other.student.full_name)}, "
                f"{format_dt(other.scheduled_at, timezone)} ({other.duration_minutes} мин). "
                "Выберите другое время."
            )
