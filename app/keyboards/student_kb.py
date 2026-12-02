from __future__ import annotations

from typing import Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def student_board_kb(board_url: Optional[str]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if board_url:
        rows.append([InlineKeyboardButton(text="🔗 Открыть доску", url=board_url)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def student_balance_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📜 История оплат и занятий", callback_data="st:history")],
        ]
    )


def student_history_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад к балансу", callback_data="st:balance")],
        ]
    )

