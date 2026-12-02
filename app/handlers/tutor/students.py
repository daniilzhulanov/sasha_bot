from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.models import Student
from app.database.repo import (
    create_student,
    deactivate_rule_and_future_lessons,
    get_student_by_id,
    get_student_rules,
    get_student_transactions,
    get_upcoming_lessons_for_student,
    list_students,
)
from app.keyboards.common import cancel_reply_kb, tutor_main_menu
from app.keyboards.tutor_kb import student_card_kb, student_rules_kb, students_list_kb, timezone_picker_kb
from app.services.billing import adjust_balance, format_lessons_word
from app.utils.time import format_dt, format_tz_label, parse_timezone_input

router = Router(name="tutor_students")


class AddStudentFSM(StatesGroup):
    full_name = State()
    board_url = State()
    timezone = State()


class EditBoardFSM(StatesGroup):
    board_url = State()


class EditTimezoneFSM(StatesGroup):
    timezone = State()


class AdjustBalanceFSM(StatesGroup):
    delta = State()
    comment = State()


async def _render_student_card(bot: Bot, student: Student) -> str:
    me = await bot.get_me()
    invite_link = f"https://t.me/{me.username}?start=inv_{student.invite_token}"
    tg_status = "✅ Подключён" if student.telegram_id else "⏳ Ещё не перешёл по ссылке"
    board_line = student.board_url or "не прикреплена"
    return (
        f"👤 <b>{student.full_name}</b>\n"
        f"🎟 Баланс: <b>{format_lessons_word(student.lesson_balance)}</b>\n"
        f"🔗 Доска: {board_line}\n"
        f"🕐 Часовой пояс: {format_tz_label(student.timezone)}\n"
        f"📱 Telegram: {tg_status}\n\n"
        f"🔑 <b>Ссылка-приглашение для ученика:</b>\n<code>{invite_link}</code>"
    )


@router.message(F.text == "👥 Ученики")
async def students_menu(message: Message, session: AsyncSession) -> None:
    students = await list_students(session, archived=False)
    text = "👥 <b>Ваши ученики:</b>" if students else "👥 Список учеников пока пуст."
    await message.answer(text, parse_mode="HTML", reply_markup=students_list_kb(students, show_archived=False))


@router.callback_query(F.data == "tut:st_list")
async def students_list_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    students = await list_students(session, archived=False)
    text = "👥 <b>Ваши ученики:</b>" if students else "👥 Список учеников пока пуст."
    await callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=students_list_kb(students, show_archived=False)
    )
    await callback.answer()


@router.callback_query(F.data == "tut:st_archive")
async def students_archive_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    students = await list_students(session, archived=True)
    text = "🗄 <b>Архив учеников:</b>" if students else "🗄 Архив пуст."
    await callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=students_list_kb(students, show_archived=True)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:st:"))
async def student_card_cb(callback: CallbackQuery, session: AsyncSession, bot: Bot) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return

    text = await _render_student_card(bot, student)
    await callback.message.edit_text(
        text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student)
    )
    await callback.answer()


@router.callback_query(F.data == "tut:st_add")
async def add_student_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AddStudentFSM.full_name)
    await callback.message.answer(
        "Введите <b>имя ученика</b> (например, Анна Иванова):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(AddStudentFSM.full_name)
async def add_student_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if not name:
        await message.answer("Введите непустое имя:")
        return
    await state.update_data(full_name=name)
    await state.set_state(AddStudentFSM.board_url)
    await message.answer(
        "Отправьте <b>ссылку на доску</b> (Miro, Sboard, Excalidraw и т.д.) или <code>-</code> чтобы пропустить:",
        parse_mode="HTML",
    )


@router.message(AddStudentFSM.board_url)
async def add_student_board(
    message: Message,
    state: FSMContext,
) -> None:
    raw = (message.text or "").strip()
    board_url = None if raw in ("-", "") else raw
    if board_url and not (board_url.startswith("http://") or board_url.startswith("https://")):
        await message.answer("Ссылка должна начинаться с http:// или https:// (либо отправьте <code>-</code>):", parse_mode="HTML")
        return

    await state.update_data(board_url=board_url)
    await state.set_state(AddStudentFSM.timezone)
    await message.answer(
        "Выберите <b>часовой пояс ученика</b> (в его расписании и напоминаниях время будет в этом поясе):",
        parse_mode="HTML",
        reply_markup=timezone_picker_kb(prefix="add_tz"),
    )


@router.callback_query(AddStudentFSM.timezone, F.data.startswith("add_tz:pick:"))
async def add_student_tz_pick(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
) -> None:
    tz_name = callback.data.split(":", 2)[2]
    data = await state.get_data()
    await state.clear()

    student = await create_student(
        session=session,
        full_name=data["full_name"],
        board_url=data.get("board_url"),
        timezone_name=tz_name,
    )
    card_text = await _render_student_card(bot, student)
    await callback.message.answer("✅ Ученик добавлен!", reply_markup=tutor_main_menu())
    await callback.message.answer(
        card_text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student)
    )
    await callback.answer()


@router.callback_query(AddStudentFSM.timezone, F.data == "add_tz:custom")
async def add_student_tz_custom(callback: CallbackQuery) -> None:
    await callback.message.answer(
        "Введите часовой пояс (например, <code>МСК+3</code>, <code>UTC+5</code> или <code>Asia/Almaty</code>):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(AddStudentFSM.timezone)
async def add_student_tz_msg(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
) -> None:
    try:
        tz_name = parse_timezone_input(message.text or "")
    except ValueError:
        await message.answer(
            "Не удалось распознать часовой пояс. Попробуйте <code>МСК+2</code>, <code>UTC+5</code> или <code>Europe/Minsk</code>:",
            parse_mode="HTML",
        )
        return

    data = await state.get_data()
    await state.clear()

    student = await create_student(
        session=session,
        full_name=data["full_name"],
        board_url=data.get("board_url"),
        timezone_name=tz_name,
    )
    card_text = await _render_student_card(bot, student)
    await message.answer("✅ Ученик добавлен!", reply_markup=tutor_main_menu())
    await message.answer(
        card_text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student)
    )


@router.callback_query(F.data.startswith("tut:st_tz:"))
async def edit_tz_start(callback: CallbackQuery, state: FSMContext) -> None:
    student_id = int(callback.data.split(":")[2])
    await state.set_state(EditTimezoneFSM.timezone)
    await state.update_data(student_id=student_id)
    await callback.message.edit_text(
        "Выберите новый <b>часовой пояс ученика</b>:",
        parse_mode="HTML",
        reply_markup=timezone_picker_kb(prefix="edit_tz", cancel_cb=f"tut:st:{student_id}"),
    )
    await callback.answer()


@router.callback_query(EditTimezoneFSM.timezone, F.data.startswith("edit_tz:pick:"))
async def edit_tz_pick(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
) -> None:
    tz_name = callback.data.split(":", 2)[2]
    data = await state.get_data()
    await state.clear()
    student = await get_student_by_id(session, data["student_id"])
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return
    student.timezone = tz_name
    await session.flush()
    text = await _render_student_card(bot, student)
    await callback.message.edit_text(
        text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student)
    )
    await callback.answer("Часовой пояс обновлён")


@router.callback_query(EditTimezoneFSM.timezone, F.data == "edit_tz:custom")
async def edit_tz_custom(callback: CallbackQuery) -> None:
    await callback.message.answer(
        "Введите часовой пояс (например, <code>МСК+3</code>, <code>UTC+5</code> или <code>Asia/Almaty</code>):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(EditTimezoneFSM.timezone)
async def edit_tz_msg(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
) -> None:
    try:
        tz_name = parse_timezone_input(message.text or "")
    except ValueError:
        await message.answer(
            "Не удалось распознать часовой пояс. Попробуйте <code>МСК+2</code>, <code>UTC+5</code> или <code>Europe/Minsk</code>:",
            parse_mode="HTML",
        )
        return

    data = await state.get_data()
    await state.clear()
    student = await get_student_by_id(session, data["student_id"])
    if student is None:
        await message.answer("Ученик не найден.", reply_markup=tutor_main_menu())
        return
    student.timezone = tz_name
    await session.flush()
    await message.answer("✅ Часовой пояс обновлён.", reply_markup=tutor_main_menu())
    text = await _render_student_card(bot, student)
    await message.answer(text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student))


@router.callback_query(F.data.startswith("tut:st_board:"))
async def edit_board_start(callback: CallbackQuery, state: FSMContext) -> None:
    student_id = int(callback.data.split(":")[2])
    await state.set_state(EditBoardFSM.board_url)
    await state.update_data(student_id=student_id)
    await callback.message.answer(
        "Отправьте новую <b>ссылку на доску</b> (или <code>-</code>, чтобы удалить):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(EditBoardFSM.board_url)
async def edit_board_save(message: Message, state: FSMContext, session: AsyncSession, bot: Bot) -> None:
    raw = (message.text or "").strip()
    board_url = None if raw in ("-", "") else raw
    if board_url and not (board_url.startswith("http://") or board_url.startswith("https://")):
        await message.answer("Ссылка должна начинаться с http:// или https:// (либо <code>-</code>):", parse_mode="HTML")
        return

    data = await state.get_data()
    student = await get_student_by_id(session, data["student_id"])
    await state.clear()
    if student is None:
        await message.answer("Ученик не найден.", reply_markup=tutor_main_menu())
        return

    student.board_url = board_url
    await session.flush()
    await message.answer("✅ Ссылка на доску обновлена.", reply_markup=tutor_main_menu())
    text = await _render_student_card(bot, student)
    await message.answer(text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student))


@router.callback_query(F.data.startswith("tut:st_adj:"))
async def adjust_balance_start(callback: CallbackQuery, state: FSMContext) -> None:
    student_id = int(callback.data.split(":")[2])
    await state.set_state(AdjustBalanceFSM.delta)
    await state.update_data(student_id=student_id)
    await callback.message.answer(
        "Введите изменение баланса (например, <code>+1</code> или <code>-1</code>):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(AdjustBalanceFSM.delta)
async def adjust_balance_delta(message: Message, state: FSMContext) -> None:
    try:
        delta = int((message.text or "").strip())
        if delta == 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите ненулевое целое число (например, 1 или -1):")
        return

    await state.update_data(delta=delta)
    await state.set_state(AdjustBalanceFSM.comment)
    await message.answer("Введите комментарий (или <code>-</code> чтобы пропустить):", parse_mode="HTML")


@router.message(AdjustBalanceFSM.comment)
async def adjust_balance_save(message: Message, state: FSMContext, session: AsyncSession, bot: Bot) -> None:
    raw = (message.text or "").strip()
    comment = None if raw in ("-", "") else raw
    data = await state.get_data()
    student = await get_student_by_id(session, data["student_id"])
    await state.clear()
    if student is None:
        await message.answer("Ученик не найден.", reply_markup=tutor_main_menu())
        return

    await adjust_balance(session, student, data["delta"], comment=comment)
    await message.answer(
        f"✅ Баланс обновлён: <b>{format_lessons_word(student.lesson_balance)}</b>",
        parse_mode="HTML",
        reply_markup=tutor_main_menu(),
    )
    text = await _render_student_card(bot, student)
    await message.answer(text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student))


@router.callback_query(F.data.startswith("tut:st_arch:"))
async def archive_student_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student:
        student.is_archived = True
        await session.flush()
    students = await list_students(session, archived=False)
    await callback.message.edit_text(
        "👥 <b>Ваши ученики:</b>", parse_mode="HTML", reply_markup=students_list_kb(students, show_archived=False)
    )
    await callback.answer("Ученик перенесён в архив")


@router.callback_query(F.data.startswith("tut:st_unarch:"))
async def unarchive_student_cb(callback: CallbackQuery, session: AsyncSession, bot: Bot) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Не найден", show_alert=True)
        return
    student.is_archived = False
    await session.flush()
    text = await _render_student_card(bot, student)
    await callback.message.edit_text(
        text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student)
    )
    await callback.answer("Ученик восстановлен")


@router.callback_query(F.data.startswith("tut:st_hist:"))
async def student_history_cb(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return

    txs = await get_student_transactions(session, student_id, limit=20)
    if not txs:
        body = "Операций пока нет."
    else:
        lines = []
        for tx in txs:
            sign = "+" if tx.lessons_delta > 0 else ""
            dt_str = format_dt(tx.created_at, settings.timezone)
            amount_part = f" ({tx.amount} BYN)" if tx.amount else ""
            comment_part = f" — {tx.comment}" if tx.comment else ""
            lines.append(f"• {dt_str}: <b>{sign}{tx.lessons_delta} ур.</b>{amount_part}{comment_part}")
        body = "\n".join(lines)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ К ученику", callback_data=f"tut:st:{student_id}")]]
    )
    await callback.message.edit_text(
        f"📜 <b>История операций — {student.full_name}</b>\n\n{body}",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:st_sched:"))
async def student_schedule_rules_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return

    rules = await get_student_rules(session, student_id)
    lessons = await get_upcoming_lessons_for_student(session, student_id, limit=8)

    lines = [f"📅 <b>Расписание — {student.full_name}</b>\n"]
    if lessons:
        lines.append("<b>Ближайшие занятия:</b>")
        for ls in lessons:
            lines.append(f"• {format_dt(ls.scheduled_at, settings.timezone)} ({ls.duration_minutes} мин)")
    else:
        lines.append("Ближайших занятий нет.")

    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=student_rules_kb(student_id, rules),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:rule_del:"))
async def delete_student_rule_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    _, _, rule_id_str, student_id_str = callback.data.split(":")
    rule_id = int(rule_id_str)
    student_id = int(student_id_str)
    cancelled_count = await deactivate_rule_and_future_lessons(session, rule_id)
    await callback.answer(f"Правило удалено (отменено будущих уроков: {cancelled_count})", show_alert=True)
    # Refresh view
    callback.data = f"tut:st_sched:{student_id}"
    await student_schedule_rules_cb(callback, session, settings)

