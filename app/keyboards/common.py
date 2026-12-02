from __future__ import annotations

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup


def tutor_main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📅 Расписание"), KeyboardButton(text="👥 Ученики")],
            [KeyboardButton(text="💳 Оплаты"), KeyboardButton(text="⚙️ Настройки")],
        ],
        resize_keyboard=True,
    )


def student_main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📅 Моё расписание"), KeyboardButton(text="🎟 Баланс уроков")],
            [KeyboardButton(text="🔗 Доска")],
        ],
        resize_keyboard=True,
    )


def cancel_reply_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )

