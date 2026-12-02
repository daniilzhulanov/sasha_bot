from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.models import ScheduleRule, Student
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
from app.keyboards.tutor_kb import (
    rule_card_kb,
    rule_edit_weekday_kb,
    student_card_kb,
    student_more_settings_kb,
    student_schedule_edit_kb,
    student_schedule_kb,
    students_list_kb,
    timezone_picker_kb,
)
from app.services.billing import adjust_balance, format_lessons_word
from app.services.schedule import update_rule_and_regenerate
from app.utils.time import WEEKDAY_SHORT_RU, format_dt, format_tz_label, parse_hhmm

router = Router(name="tutor_students")


class AddStudentFSM(StatesGroup):
    full_name = State()
    board_url = State()
    timezone = State()


class EditBoardFSM(StatesGroup):
    board_url = State()


class AdjustBalanceFSM(StatesGroup):
    delta = State()
    comment = State()


class RuleEditFSM(StatesGroup):
    picking_weekday = State()
    entering_time = State()


async def _render_student_card(bot: Bot, student: Student) -> str:
    me = await bot.get_me()
    invite_link = f"https://t.me/{me.username}?start=inv_{student.invite_token}"
    if student.telegram_id:
        tg_link = f'<a href="tg://user?id={student.telegram_id}">профиль</a>'
        try:
            chat = await bot.get_chat(student.telegram_id)
            if chat.username:
                tg_status = f"✅ @{chat.username} ({tg_link})"
            else:
                tg_status = f"✅ Подключён ({tg_link})"
        except Exception:
            tg_status = f"✅ Подключён ({tg_link})"
    else:
        tg_status = "⏳ Ещё не перешёл по ссылке"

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


@router.callback_query(F.data.startswith("tut:st_more:"))
async def student_more_settings_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return
    await callback.message.edit_text(
        f"⚙️ <b>Доп. настройки — {student.full_name}</b>",
        parse_mode="HTML",
        reply_markup=student_more_settings_kb(student),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:st_unlink:"))
async def unlink_student_confirm_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔌 Да, отвязать Telegram", callback_data=f"tut:st_unlink_ok:{student_id}")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"tut:st_more:{student_id}")],
        ]
    )
    await callback.message.edit_text(
        f"⚠️ Отвязать Telegram от карточки ученика <b>{student.full_name}</b>?\n"
        "После этого ученик сможет заново подключиться по инвайт-ссылке.",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:st_unlink_ok:"))
async def unlink_student_tg_cb(callback: CallbackQuery, session: AsyncSession, bot: Bot) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return
    student.telegram_id = None
    await session.flush()
    text = await _render_student_card(bot, student)
    await callback.message.edit_text(
        text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=student_card_kb(student)
    )
    await callback.answer("Telegram отвязан", show_alert=True)


@router.callback_query(F.data.startswith("tut:st_del:"))
async def delete_student_confirm_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Да, удалить навсегда", callback_data=f"tut:st_del_ok:{student_id}")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"tut:st_more:{student_id}")],
        ]
    )
    await callback.message.edit_text(
        f"⚠️ Вы уверены, что хотите <b>полностью удалить</b> ученика <b>{student.full_name}</b> "
        "вместе с его расписанием и историей?",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:st_del_ok:"))
async def delete_student_execute_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is not None:
        await session.delete(student)
        await session.flush()
    students = await list_students(session, archived=False)
    await callback.message.edit_text(
        "👥 <b>Ваши ученики:</b>", parse_mode="HTML", reply_markup=students_list_kb(students, show_archived=False)
    )
    await callback.answer("Ученик удалён")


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


async def _render_student_schedule_text(
    session: AsyncSession,
    student_id: int,
    student_name: str,
    tz_name: str,
) -> str:
    lessons = await get_upcoming_lessons_for_student(session, student_id, limit=8)
    lines = [f"📅 <b>Расписание — {student_name}</b>\n"]
    if lessons:
        lines.append("<b>Ближайшие занятия:</b>")
        for ls in lessons:
            lines.append(f"• {format_dt(ls.scheduled_at, tz_name)} ({ls.duration_minutes} мин)")
    else:
        lines.append("Ближайших занятий нет.")
    return "\n".join(lines)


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

    text = await _render_student_schedule_text(session, student_id, student.full_name, settings.timezone)
    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=student_schedule_kb(student_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:st_sched_edit:"))
async def student_schedule_edit_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
    state: FSMContext,
) -> None:
    await state.clear()
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return

    rules = await get_student_rules(session, student_id)
    lessons = await get_upcoming_lessons_for_student(session, student_id, limit=8)
    await callback.message.edit_text(
        f"✏️ <b>Редактирование расписания — {student.full_name}</b>\n\n"
        "Выберите правило для редактирования или удаления либо конкретное занятие для переноса/отмены:",
        parse_mode="HTML",
        reply_markup=student_schedule_edit_kb(student_id, rules, lessons, settings.timezone),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:rule:"))
async def rule_card_cb(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    _, _, rule_id_str, student_id_str = callback.data.split(":")
    rule_id = int(rule_id_str)
    student_id = int(student_id_str)
    rule = await session.get(ScheduleRule, rule_id)
    if rule is None or not rule.is_active or rule.student_id != student_id:
        await callback.answer("Правило не найдено", show_alert=True)
        return

    if rule.recurrence_type == "weekly":
        wds = ", ".join(WEEKDAY_SHORT_RU[int(x)] for x in (rule.weekdays or "").split(",") if x)
        desc = f"Еженедельно ({wds})"
    elif rule.recurrence_type == "biweekly":
        wds = ", ".join(WEEKDAY_SHORT_RU[int(x)] for x in (rule.weekdays or "").split(",") if x)
        desc = f"Раз в 2 недели ({wds})"
    else:
        desc = f"Каждые {rule.interval_days} дн."

    await callback.message.edit_text(
        f"🔁 <b>Регулярное правило</b>\n"
        f"📅 Периодичность: {desc}\n"
        f"🕒 Время: {rule.start_time} ({rule.duration_minutes} мин)\n\n"
        "Изменить день или время будущих занятий либо удалить правило:",
        parse_mode="HTML",
        reply_markup=rule_card_kb(rule_id, student_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:rule_edit:"))
async def rule_edit_start_cb(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    _, _, rule_id_str, student_id_str = callback.data.split(":")
    rule_id = int(rule_id_str)
    student_id = int(student_id_str)
    rule = await session.get(ScheduleRule, rule_id)
    if rule is None or not rule.is_active or rule.student_id != student_id:
        await callback.answer("Правило не найдено", show_alert=True)
        return

    await state.clear()
    await state.update_data(rule_id=rule_id, student_id=student_id, new_weekdays=rule.weekdays, start_time=rule.start_time)
    if rule.recurrence_type in ("weekly", "biweekly"):
        await state.set_state(RuleEditFSM.picking_weekday)
        await callback.message.edit_text(
            "📅 Выберите <b>новый день недели</b> для этого правила (или оставьте текущий):",
            parse_mode="HTML",
            reply_markup=rule_edit_weekday_kb(rule_id, student_id),
        )
    else:
        await state.set_state(RuleEditFSM.entering_time)
        await callback.message.answer(
            f"Введите <b>новое время</b> начала в формате <code>ЧЧ:ММ</code> (сейчас {rule.start_time}):",
            parse_mode="HTML",
            reply_markup=cancel_reply_kb(),
        )
    await callback.answer()


@router.callback_query(RuleEditFSM.picking_weekday, F.data.startswith("rule_ed:wd:"))
async def rule_edit_wd_pick(callback: CallbackQuery, state: FSMContext) -> None:
    wd = callback.data.split(":")[2]
    await state.update_data(new_weekdays=wd)
    await state.set_state(RuleEditFSM.entering_time)
    await callback.message.answer(
        f"Выбран день: <b>{WEEKDAY_SHORT_RU[int(wd)]}</b>.\n"
        "Введите время в формате <code>ЧЧ:ММ</code> или отправьте <code>-</code>, чтобы оставить текущее:",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.callback_query(RuleEditFSM.picking_weekday, F.data == "rule_ed:keep_wd")
async def rule_edit_wd_keep(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(RuleEditFSM.entering_time)
    await callback.message.answer(
        "Введите время в формате <code>ЧЧ:ММ</code> или отправьте <code>-</code>, чтобы оставить текущее:",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(RuleEditFSM.entering_time)
async def rule_edit_time_save(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    data = await state.get_data()
    raw = (message.text or "").strip()
    try:
        t_start = parse_hhmm(data["start_time"] if raw == "-" else raw)
    except ValueError:
        await message.answer("Введите время в формате <code>ЧЧ:ММ</code>, например <code>18:00</code>:", parse_mode="HTML")
        return

    await state.clear()

    rule = await session.get(ScheduleRule, data["rule_id"])
    student_id: int = data["student_id"]
    if rule is None or not rule.is_active or rule.student_id != student_id:
        await message.answer("Правило не найдено.", reply_markup=tutor_main_menu())
        return

    new_time = t_start.strftime("%H:%M")
    new_wds = data.get("new_weekdays")
    created = await update_rule_and_regenerate(
        session,
        rule,
        tutor_tz=settings.timezone,
        new_weekdays=new_wds,
        new_start_time=new_time,
        horizon_days=180,
    )
    await message.answer(
        f"✅ Правило обновлено! Новое время: <b>{new_time}</b>.\n"
        f"Запланировано занятий на ближайшие 6 месяцев: <b>{len(created)}</b>.",
        parse_mode="HTML",
        reply_markup=tutor_main_menu(),
    )
    await message.answer("Вернуться к расписанию ученика:", reply_markup=student_schedule_kb(student_id))


@router.callback_query(F.data.startswith("tut:rule_del:"))
async def delete_student_rule_confirm_cb(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    _, _, rule_id_str, student_id_str = callback.data.split(":")
    rule = await session.get(ScheduleRule, int(rule_id_str))
    if rule is None or not rule.is_active or rule.student_id != int(student_id_str):
        await callback.answer("Правило не найдено", show_alert=True)
        return
    await state.clear()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🗑 Да, удалить правило",
                    callback_data=f"tut:rule_del_ok:{rule_id_str}:{student_id_str}",
                )
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"tut:rule:{rule_id_str}:{student_id_str}")],
        ]
    )
    await callback.message.edit_text(
        "⚠️ Удалить это регулярное правило? Все будущие запланированные по нему уроки будут отменены.",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:rule_del_ok:"))
async def delete_student_rule_execute_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    _, _, rule_id_str, student_id_str = callback.data.split(":")
    rule_id = int(rule_id_str)
    student_id = int(student_id_str)
    rule = await session.get(ScheduleRule, rule_id)
    if rule is None or not rule.is_active or rule.student_id != student_id:
        await callback.answer("Правило не найдено или уже удалено", show_alert=True)
        return
    cancelled_count = await deactivate_rule_and_future_lessons(session, rule_id)
    await session.flush()

    student = await get_student_by_id(session, student_id)
    if student is not None:
        rules = await get_student_rules(session, student_id)
        lessons = await get_upcoming_lessons_for_student(session, student_id, limit=8)
        await callback.message.edit_text(
            f"✏️ <b>Редактирование расписания — {student.full_name}</b>\n\n"
            "Выберите правило для редактирования или удаления либо конкретное занятие для переноса/отмены:",
            parse_mode="HTML",
            reply_markup=student_schedule_edit_kb(student_id, rules, lessons, settings.timezone),
        )
    await callback.answer(f"Правило удалено (отменено будущих уроков: {cancelled_count})", show_alert=True)

