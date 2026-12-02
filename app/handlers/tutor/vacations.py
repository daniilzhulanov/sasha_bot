from datetime import datetime

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.models import Student, Vacation
from app.database.repo import list_students
from app.keyboards.common import cancel_reply_kb, tutor_main_menu
from app.services.vacations import add_vacation, remove_vacation

router = Router(name="tutor_vacations")


class VacationFSM(StatesGroup):
    dates = State()


@router.callback_query(F.data == "tut:vacations")
async def vacation_menu(callback: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    rows = [[InlineKeyboardButton(text="🏖 Пауза для всех", callback_data="vac:add:all")]]
    for student in await list_students(session, archived=False):
        rows.append([InlineKeyboardButton(text=f"Пауза: {student.full_name}", callback_data=f"vac:add:{student.id}")])
    vacations = (await session.scalars(select(Vacation).order_by(Vacation.start_date))).all()
    for vacation in vacations:
        student = await session.get(Student, vacation.student_id) if vacation.student_id else None
        who = student.full_name if student else "Все ученики"
        rows.append([InlineKeyboardButton(
            text=f"Снять паузу: {who} {vacation.start_date:%d.%m.%Y}–{vacation.end_date:%d.%m.%Y}",
            callback_data=f"vac:remove:{vacation.id}",
        )])
    rows.append([InlineKeyboardButton(text="⬅️ Настройки", callback_data="tut:settings")])
    await callback.message.edit_text(
        "🏖 <b>Отпуск / каникулы</b>\nВыберите ученика или всех. Даты включают первый и последний день. "
        "Занятия на эти даты пропускаются без списания, регулярные правила сохраняются. "
        "После окончания паузы расписание продолжается автоматически.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("vac:add:"))
async def vacation_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    value = callback.data.split(":")[2]
    student_id = None if value == "all" else int(value)
    if student_id is not None and await session.get(Student, student_id) is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return
    await state.set_state(VacationFSM.dates)
    await state.update_data(vacation_student_id=student_id)
    await callback.message.answer(
        "Введите начало и конец паузы: <code>20.12.2026 10.01.2027</code> (по времени репетитора).",
        parse_mode="HTML", reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(VacationFSM.dates)
async def vacation_save(message: Message, state: FSMContext, session: AsyncSession, settings: Settings):
    try:
        parts = (message.text or "").split()
        if len(parts) != 2:
            raise ValueError
        start, end = [datetime.strptime(part, "%d.%m.%Y").date() for part in parts]
        if start > end or start < datetime.now(settings.tz).date() or end.year >= 9999:
            raise ValueError
    except ValueError:
        await message.answer("Введите две даты ДД.ММ.ГГГГ через пробел. Начало — не раньше сегодня, конец — не раньше начала.")
        return
    data = await state.get_data()
    count = await add_vacation(session, data["vacation_student_id"], start, end, settings.timezone)
    await state.clear()
    await message.answer(
        f"✅ Пауза с {start:%d.%m.%Y} по {end:%d.%m.%Y}. Приостановлено занятий: {count}. Баланс сохранён.",
        reply_markup=tutor_main_menu(),
    )


@router.callback_query(F.data.startswith("vac:remove:"))
async def vacation_remove_ask(callback: CallbackQuery):
    vacation_id = int(callback.data.split(":")[2])
    await callback.message.edit_text("Снять паузу? Будущие занятия снова появятся в расписании.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Да, снять паузу", callback_data=f"vac:confirm:{vacation_id}")],
        [InlineKeyboardButton(text="Отмена", callback_data="tut:vacations")],
    ]))
    await callback.answer()


@router.callback_query(F.data.startswith("vac:confirm:"))
async def vacation_remove(callback: CallbackQuery, session: AsyncSession, settings: Settings, state: FSMContext):
    vacation = await session.get(Vacation, int(callback.data.split(":")[2]))
    if vacation:
        await remove_vacation(session, vacation, settings.timezone)
    await vacation_menu(callback, session, state)
