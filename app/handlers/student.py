from __future__ import annotations

from typing import Optional

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Student
from app.database.repo import get_student_transactions, get_upcoming_lessons_for_student
from app.keyboards.student_kb import student_balance_kb, student_board_kb, student_history_kb
from app.services.billing import format_lessons_word
from app.utils.texts import CANCELLATION_RULES_TEXT
from app.utils.time import format_dt, format_tz_label

router = Router(name="student")


def _require_student(role: str, student: Optional[Student]) -> Optional[Student]:
    if role == "student" and student is not None:
        return student
    return None


@router.message(F.text == "📅 Моё расписание")
async def student_schedule(
    message: Message,
    session: AsyncSession,
    role: str,
    student: Optional[Student],
) -> None:
    st = _require_student(role, student)
    if st is None:
        return

    lessons = await get_upcoming_lessons_for_student(session, st.id, limit=15)
    if not lessons:
        await message.answer("📅 У вас пока нет запланированных занятий.")
        return

    tz_label = format_tz_label(st.timezone)
    lines = [
        "📅 <b>Ваши ближайшие занятия:</b>",
        f"<i>Время указано в вашем часовом поясе: {tz_label}</i>\n",
    ]
    for idx, lesson in enumerate(lessons, start=1):
        dt_str = format_dt(lesson.scheduled_at, st.timezone)
        line = f"{idx}. <b>{dt_str}</b> ({lesson.duration_minutes} мин)"
        if lesson.topic:
            line += f"\n   📝 {lesson.topic}"
        lines.append(line)

    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(F.text == "🎟 Баланс уроков")
async def student_balance(
    message: Message,
    role: str,
    student: Optional[Student],
) -> None:
    st = _require_student(role, student)
    if st is None:
        return

    balance_str = format_lessons_word(st.lesson_balance)
    status_hint = ""
    if st.lesson_balance <= 0:
        status_hint = "\n⚠️ Оплаченные уроки закончились — не забудьте пополнить баланс."
    elif st.lesson_balance == 1:
        status_hint = "\n🟡 Остался 1 оплаченный урок."

    await message.answer(
        f"🎟 <b>Ваш баланс:</b> {balance_str}{status_hint}",
        parse_mode="HTML",
        reply_markup=student_balance_kb(),
    )


@router.callback_query(F.data == "st:balance")
async def student_balance_cb(
    callback: CallbackQuery,
    role: str,
    student: Optional[Student],
) -> None:
    st = _require_student(role, student)
    if st is None:
        await callback.answer("Доступно только ученикам", show_alert=True)
        return

    balance_str = format_lessons_word(st.lesson_balance)
    await callback.message.edit_text(
        f"🎟 <b>Ваш баланс:</b> {balance_str}",
        parse_mode="HTML",
        reply_markup=student_balance_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == "st:history")
async def student_history_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
    student: Optional[Student],
) -> None:
    st = _require_student(role, student)
    if st is None:
        await callback.answer("Доступно только ученикам", show_alert=True)
        return

    txs = await get_student_transactions(session, st.id, limit=15)
    if not txs:
        await callback.message.edit_text(
            "📜 История оплат и занятий пока пуста.",
            reply_markup=student_history_kb(),
        )
        await callback.answer()
        return

    lines = ["📜 <b>Последние операции:</b>\n"]
    for tx in txs:
        sign = "+" if tx.lessons_delta > 0 else ""
        dt_str = format_dt(tx.created_at, st.timezone)
        comment_part = f" — {tx.comment}" if tx.comment else ""
        lines.append(f"• {dt_str}: <b>{sign}{tx.lessons_delta} ур.</b>{comment_part}")

    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=student_history_kb(),
    )
    await callback.answer()


@router.message(F.text == "🔗 Доска")
async def student_board(
    message: Message,
    role: str,
    student: Optional[Student],
) -> None:
    st = _require_student(role, student)
    if st is None:
        return

    if not st.board_url:
        await message.answer("🔗 Репетитор ещё не прикрепил ссылку на доску.")
        return

    await message.answer(
        "🔗 <b>Ваша интерактивная доска для занятий:</b>",
        parse_mode="HTML",
        reply_markup=student_board_kb(st.board_url),
    )


@router.message(F.text == "📌 Правила")
async def student_rules(
    message: Message,
    role: str,
    student: Optional[Student],
) -> None:
    if _require_student(role, student) is None:
        return
    await message.answer(CANCELLATION_RULES_TEXT, parse_mode="HTML")

