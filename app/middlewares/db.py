from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.database.repo import get_student_by_tg_id
from app.services.availability import ScheduleUnavailable
from app.keyboards.common import tutor_main_menu


class DbAndRoleMiddleware(BaseMiddleware):
    """Inject DB session, app settings, and user role ('tutor' | 'student' | 'guest')."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self.session_factory = session_factory
        self.settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        async with self.session_factory() as session:
            data["session"] = session
            data["settings"] = self.settings

            tg_user: User | None = data.get("event_from_user")
            if tg_user and tg_user.id in self.settings.tutor_ids:
                data["role"] = "tutor"
                data["student"] = None
            elif tg_user:
                student = await get_student_by_tg_id(session, tg_user.id)
                if student is not None:
                    data["role"] = "student"
                    data["student"] = student
                else:
                    data["role"] = "guest"
                    data["student"] = None
            else:
                data["role"] = "guest"
                data["student"] = None

            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except ScheduleUnavailable as exc:
                await session.rollback()
                state = data.get("state")
                if state:
                    await state.clear()
                message = getattr(event, "message", None)
                callback = getattr(event, "callback_query", None)
                if callback:
                    await callback.answer()
                    message = callback.message
                if message:
                    await message.answer(
                        f"⚠️ Изменения не сохранены.\n{exc}\nОткройте расписание и повторите действие.",
                        parse_mode="HTML", reply_markup=tutor_main_menu(),
                    )
                return None
            except Exception:
                await session.rollback()
                raise

