from __future__ import annotations

from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject


class IsTutorFilter(BaseFilter):
    """Allow handler only when middleware resolved role == 'tutor'."""

    async def __call__(self, event: TelegramObject, role: str = "guest") -> bool:
        return role == "tutor"

