from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Iterable

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.utils.time import MONTHS_RU, WEEKDAY_SHORT_RU


def build_month_calendar(
    year: int,
    month: int,
    prefix: str,
    marked_days: Iterable[int] = (),
    include_quick_days: bool = True,
    back_callback: str | None = None,
) -> InlineKeyboardMarkup:
    """Build an inline month calendar.

    Callback formats:
    - `{prefix}:nav:{year}:{month}` -> switch month
    - `{prefix}:day:{YYYY-MM-DD}` -> select a day
    - `{prefix}:ignore` -> non-clickable header
    """
    marked = set(marked_days)
    rows: list[list[InlineKeyboardButton]] = []

    prev_month = month - 1
    prev_year = year
    if prev_month == 0:
        prev_month = 12
        prev_year -= 1

    next_month = month + 1
    next_year = year
    if next_month == 13:
        next_month = 1
        next_year += 1

    rows.append(
        [
            InlineKeyboardButton(text="◀️", callback_data=f"{prefix}:nav:{prev_year}:{prev_month}"),
            InlineKeyboardButton(text=f"{MONTHS_RU[month]} {year}", callback_data=f"{prefix}:ignore"),
            InlineKeyboardButton(text="▶️", callback_data=f"{prefix}:nav:{next_year}:{next_month}"),
        ]
    )

    rows.append(
        [InlineKeyboardButton(text=wd, callback_data=f"{prefix}:ignore") for wd in WEEKDAY_SHORT_RU]
    )

    cal = calendar.Calendar(firstweekday=0)
    for week in cal.monthdayscalendar(year, month):
        row: list[InlineKeyboardButton] = []
        for day_num in week:
            if day_num == 0:
                row.append(InlineKeyboardButton(text=" ", callback_data=f"{prefix}:ignore"))
            else:
                label = f"•{day_num}" if day_num in marked else str(day_num)
                iso = date(year, month, day_num).isoformat()
                row.append(InlineKeyboardButton(text=label, callback_data=f"{prefix}:day:{iso}"))
        rows.append(row)

    if include_quick_days:
        today = date.today()
        tomorrow = today + timedelta(days=1)
        rows.append(
            [
                InlineKeyboardButton(text="Сегодня", callback_data=f"{prefix}:day:{today.isoformat()}"),
                InlineKeyboardButton(text="Завтра", callback_data=f"{prefix}:day:{tomorrow.isoformat()}"),
            ]
        )

    if back_callback:
        rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)])

    return InlineKeyboardMarkup(inline_keyboard=rows)

