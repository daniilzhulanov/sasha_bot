from __future__ import annotations

import sqlite3

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.repo import get_or_create_tutor_settings
from app.config import Settings
from app.services.backup import send_database_backup, BACKUP_RECIPIENT
from app.keyboards.common import cancel_reply_kb, tutor_main_menu
from app.keyboards.tutor_kb import tutor_settings_kb
from app.utils.time import parse_hhmm

router = Router(name="tutor_settings")


class SettingsFSM(StatesGroup):
    payment_details = State()
    reminder_minutes = State()
    summary_time = State()


def _format_settings_text(payment_details: str | None, remind_min: int, auto_pay: bool, summary_time: str) -> str:
    details = payment_details or "не заданы"
    auto_str = "Включено" if auto_pay else "Выключено"
    return (
        "⚙️ <b>Настройки репетитора</b>\n\n"
        f"💳 <b>Реквизиты для оплаты:</b>\n{details}\n\n"
        f"⏰ <b>Напоминание до урока:</b> за {remind_min} мин.\n"
        f"🔔 <b>Авто-напоминание об оплате (при балансе ≤ 1 и за сутки при ≤ 0):</b> {auto_str}\n"
        f"🌅 Ежедневная сводка: в {summary_time} МСК\n"
        f"💾 Получатель резервной копии: {BACKUP_RECIPIENT}"
    )


@router.message(F.text == "⚙️ Настройки")
async def settings_menu(message: Message, session: AsyncSession) -> None:
    cfg = await get_or_create_tutor_settings(session)
    await message.answer(
        _format_settings_text(cfg.payment_details, cfg.reminder_minutes_before, cfg.auto_payment_reminder_enabled, cfg.daily_summary_time),
        parse_mode="HTML",
        reply_markup=tutor_settings_kb(cfg.auto_payment_reminder_enabled),
    )


@router.callback_query(F.data == "tut:toggle_auto_pay")
async def toggle_auto_pay_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    cfg = await get_or_create_tutor_settings(session)
    cfg.auto_payment_reminder_enabled = not cfg.auto_payment_reminder_enabled
    await session.flush()
    await callback.message.edit_text(
        _format_settings_text(cfg.payment_details, cfg.reminder_minutes_before, cfg.auto_payment_reminder_enabled, cfg.daily_summary_time),
        parse_mode="HTML",
        reply_markup=tutor_settings_kb(cfg.auto_payment_reminder_enabled),
    )
    await callback.answer("Сохранено")


@router.callback_query(F.data == "tut:settings")
async def settings_back(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    cfg = await get_or_create_tutor_settings(session)
    await callback.message.edit_text(
        _format_settings_text(cfg.payment_details, cfg.reminder_minutes_before, cfg.auto_payment_reminder_enabled, cfg.daily_summary_time),
        parse_mode="HTML", reply_markup=tutor_settings_kb(cfg.auto_payment_reminder_enabled),
    )
    await callback.answer()


@router.callback_query(F.data == "tut:backup")
async def backup_database(callback: CallbackQuery, bot: Bot, settings: Settings):
    await callback.answer("Готовлю резервную копию…")
    try:
        await send_database_backup(bot, settings.database_url)
    except ValueError as exc:
        await callback.message.answer(str(exc))
    except TelegramAPIError:
        await callback.message.answer(
            f"Не удалось отправить файл. Пользователь {BACKUP_RECIPIENT} должен открыть бота, нажать /start и не блокировать его."
        )
    except (OSError, sqlite3.Error):
        await callback.message.answer("Не удалось создать копию базы. Проверьте доступ к файлу и свободное место.")
    else:
        await callback.message.answer(f"✅ Резервная копия отправлена пользователю {BACKUP_RECIPIENT}.")


@router.callback_query(F.data == "tut:set_summary_time")
async def set_summary_time_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    cfg = await get_or_create_tutor_settings(session)
    await state.set_state(SettingsFSM.summary_time)
    await callback.message.answer(
        f"Сейчас сводка приходит в {cfg.daily_summary_time} МСК.\n"
        "Введите новое время по Москве в формате <code>ЧЧ:ММ</code>, например <code>09:00</code>.\n"
        "Если сегодняшняя сводка уже отправлена, повторной отправки не будет.",
        parse_mode="HTML", reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(SettingsFSM.summary_time)
async def set_summary_time_save(message: Message, state: FSMContext, session: AsyncSession) -> None:
    try:
        summary_time = parse_hhmm(message.text or "").strftime("%H:%M")
    except ValueError:
        await message.answer("Введите время от 00:00 до 23:59 в формате ЧЧ:ММ, например 09:00:")
        return
    cfg = await get_or_create_tutor_settings(session)
    cfg.daily_summary_time = summary_time
    await session.flush()
    await state.clear()
    await message.answer(
        f"✅ Ежедневная сводка будет приходить в {summary_time} МСК.\n"
        "Если выбранное время сегодня уже прошло, а сводка ещё не отправлена, она придёт в ближайшую минуту.",
        reply_markup=tutor_main_menu(),
    )


@router.callback_query(F.data == "tut:set_pay_details")
async def set_pay_details_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsFSM.payment_details)
    await callback.message.answer(
        "Отправьте текст <b>реквизитов для оплаты</b> (карта, СБП, банк) или <code>-</code> чтобы очистить:",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(SettingsFSM.payment_details)
async def set_pay_details_save(message: Message, state: FSMContext, session: AsyncSession) -> None:
    raw = (message.text or "").strip()
    cfg = await get_or_create_tutor_settings(session)
    cfg.payment_details = None if raw in ("-", "") else raw
    await session.flush()
    await state.clear()
    await message.answer("✅ Реквизиты обновлены.", reply_markup=tutor_main_menu())


@router.callback_query(F.data == "tut:set_remind_min")
async def set_remind_min_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsFSM.reminder_minutes)
    await callback.message.answer(
        "За сколько <b>минут</b> до урока присылать напоминание? (например, <code>60</code>):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(SettingsFSM.reminder_minutes)
async def set_remind_min_save(message: Message, state: FSMContext, session: AsyncSession) -> None:
    try:
        mins = int((message.text or "").strip())
        if mins < 5 or mins > 1440:
            raise ValueError
    except ValueError:
        await message.answer("Введите число от 5 до 1440:")
        return

    cfg = await get_or_create_tutor_settings(session)
    cfg.reminder_minutes_before = mins
    await session.flush()
    await state.clear()
    await message.answer(f"✅ Напоминание будет приходить за {mins} мин. до урока.", reply_markup=tutor_main_menu())

