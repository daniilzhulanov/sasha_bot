from __future__ import annotations

from typing import Optional

from aiogram import Bot, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.models import Student
from app.database.repo import get_student_by_invite
from app.keyboards.common import student_main_menu, tutor_main_menu

router = Router(name="common")


@router.message(F.text == "❌ Отмена")
async def cancel_fsm(message: Message, state: FSMContext, role: str) -> None:
    await state.clear()
    if role == "tutor":
        await message.answer("Действие отменено.", reply_markup=tutor_main_menu())
    elif role == "student":
        await message.answer("Действие отменено.", reply_markup=student_main_menu())
    else:
        await message.answer("Действие отменено.")


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    command: CommandObject,
    session: AsyncSession,
    bot: Bot,
    settings: Settings,
    role: str,
    student: Optional[Student],
    state: FSMContext,
) -> None:
    await state.clear()

    if role == "tutor":
        await message.answer(
            "👋 Добро пожаловать в <b>кабинет репетитора</b>!\n\n"
            "Используйте меню ниже для управления расписанием, учениками и оплатами.",
            parse_mode="HTML",
            reply_markup=tutor_main_menu(),
        )
        return

    args = (command.args or "").strip()
    if args.startswith("inv_"):
        token = args[4:]
        target_student = await get_student_by_invite(session, token)
        if target_student is None or target_student.is_archived:
            await message.answer(
                "❌ Ссылка-приглашение недействительна или устарела. Обратитесь к репетитору."
            )
            return

        if target_student.telegram_id is not None and target_student.telegram_id != message.from_user.id:
            await message.answer(
                "⚠️ Эта ссылка-приглашение уже привязана к другому аккаунту Telegram."
            )
            return

        first_link = target_student.telegram_id is None
        target_student.telegram_id = message.from_user.id
        await session.flush()

        if first_link:
            for tutor_id in settings.tutor_ids:
                try:
                    await bot.send_message(
                        tutor_id,
                        f"✅ Ученик <b>{target_student.full_name}</b> подключился к боту!",
                        parse_mode="HTML",
                    )
                except Exception:
                    pass

        await message.answer(
            f"👋 Привет, <b>{target_student.full_name}</b>!\n"
            "Ваш личный кабинет подключён. Здесь можно смотреть расписание, баланс уроков и ссылку на доску.",
            parse_mode="HTML",
            reply_markup=student_main_menu(),
        )
        return

    if role == "student" and student is not None:
        await message.answer(
            f"👋 С возвращением, <b>{student.full_name}</b>!",
            parse_mode="HTML",
            reply_markup=student_main_menu(),
        )
        return

    tg_id = message.from_user.id if message.from_user else "неизвестно"
    await message.answer(
        "👋 Привет! Это бот-личный кабинет для занятий с репетитором.\n\n"
        "Чтобы подключить ваш профиль, перейдите по <b>ссылке-приглашению</b> от репетитора.\n"
        f"Ваш Telegram ID: <code>{tg_id}</code>",
        parse_mode="HTML",
    )

