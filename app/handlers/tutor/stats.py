from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.repo import get_tutor_statistics
from app.keyboards.tutor_kb import stats_period_kb
from app.services.billing import format_lessons_word

router = Router(name="tutor_stats")

PERIOD_TITLES = {
    "week": "за последние 7 дней",
    "month": "за последние 30 дней",
    "all": "за всё время",
}


def _since_for_period(period: str) -> datetime | None:
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    if period == "week":
        return now_utc - timedelta(days=7)
    if period == "month":
        return now_utc - timedelta(days=30)
    return None


def _render_stats(period: str, data: dict[str, int]) -> str:
    title = PERIOD_TITLES.get(period, "за 30 дней")
    adj_sign = "+" if data["adj_lessons"] > 0 else ""
    return (
        f"📊 <b>Статистика ({title})</b>\n\n"
        "<b>📚 Уроки:</b>\n"
        f"• Проведено: <b>{data['completed']}</b>\n"
        f"• Отменено: <b>{data['cancelled']}</b>\n"
        f"• Перенесено: <b>{data['rescheduled']}</b>\n"
        f"• Запланировано впереди: <b>{data['planned_upcoming']}</b>\n\n"
        "<b>💳 Операции:</b>\n"
        f"• Оплат: <b>{data['pay_count']}</b> (+{data['pay_lessons']} ур., сумма: <b>{data['pay_amount']} BYN</b>)\n"
        f"• Списаний: <b>{data['ded_count']}</b> (-{data['ded_lessons']} ур.)\n"
        f"• Корректировок: <b>{data['adj_count']}</b> ({adj_sign}{data['adj_lessons']} ур.)\n\n"
        "<b>👥 Ученики сейчас:</b>\n"
        f"• Активных учеников: <b>{data['active_students']}</b>\n"
        f"• Суммарный остаток на балансах: <b>{format_lessons_word(data['total_balance'])}</b>"
    )


@router.message(F.text == "📊 Статистика")
async def stats_menu(message: Message, session: AsyncSession) -> None:
    period = "month"
    data = await get_tutor_statistics(session, since_utc=_since_for_period(period))
    await message.answer(
        _render_stats(period, data),
        parse_mode="HTML",
        reply_markup=stats_period_kb(period),
    )


@router.callback_query(F.data.startswith("tut:stats:"))
async def stats_period_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    period = callback.data.split(":")[2]
    data = await get_tutor_statistics(session, since_utc=_since_for_period(period))
    await callback.message.edit_text(
        _render_stats(period, data),
        parse_mode="HTML",
        reply_markup=stats_period_kb(period),
    )
    await callback.answer()

