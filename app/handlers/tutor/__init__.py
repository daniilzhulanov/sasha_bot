from __future__ import annotations

from aiogram import Router

from app.handlers.tutor import payments, schedule, settings, stats, students, vacations
from app.handlers.tutor.filters import IsTutorFilter

tutor_router = Router(name="tutor")
tutor_router.message.filter(IsTutorFilter())
tutor_router.callback_query.filter(IsTutorFilter())

tutor_router.include_router(students.router)
tutor_router.include_router(payments.router)
tutor_router.include_router(schedule.router)
tutor_router.include_router(stats.router)
tutor_router.include_router(settings.router)
tutor_router.include_router(vacations.router)

