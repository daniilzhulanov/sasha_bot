from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.models import Lesson, ScheduleRule
from app.database.repo import get_lesson_by_id, get_lessons_in_range, list_students
from app.keyboards.calendar_kb import build_month_calendar
from app.keyboards.common import cancel_reply_kb, tutor_main_menu
from app.keyboards.tutor_kb import (
    day_lessons_kb,
    deduct_confirm_kb,
    duration_picker_kb,
    lesson_card_kb,
    pick_student_for_schedule_kb,
    recurrence_type_kb,
    schedule_root_kb,
    weekdays_picker_kb,
)
from app.services.billing import format_lessons_word
from app.services.availability import ensure_available
from app.services.notifications import notify_low_balance_if_needed
from app.services.schedule import (
    cancel_lesson,
    complete_lesson,
    generate_lessons_for_rule,
    reschedule_lesson,
)
from app.utils.time import WEEKDAY_SHORT_RU, format_dt, from_utc_naive, parse_hhmm, to_utc_naive

router = Router(name="tutor_schedule")

STATUS_LABELS = {
    "paused": "Каникулы",
    "planned": "Запланирован",
    "completed": "Проведён",
    "cancelled": "Отменён",
    "rescheduled": "Перенесён",
}


class ScheduleAddFSM(StatesGroup):
    picking_date = State()
    picking_weekdays = State()
    entering_interval = State()
    entering_time = State()
    picking_duration = State()


class RescheduleFSM(StatesGroup):
    picking_date = State()
    entering_time = State()


class TopicFSM(StatesGroup):
    entering_topic = State()


async def _marked_days_for_month(
    session: AsyncSession,
    year: int,
    month: int,
    tz_name: str,
) -> set[int]:
    last_day = calendar.monthrange(year, month)[1]
    start_local = datetime(year, month, 1, 0, 0)
    end_local = datetime(year, month, last_day, 23, 59, 59) + timedelta(seconds=1)
    start_utc = to_utc_naive(start_local, tz_name)
    end_utc = to_utc_naive(end_local, tz_name)
    lessons = await get_lessons_in_range(session, start_utc, end_utc, statuses=("planned",))
    return {from_utc_naive(ls.scheduled_at, tz_name).day for ls in lessons}


@router.message(F.text == "📅 Расписание")
async def schedule_root_msg(message: Message) -> None:
    await message.answer(
        "📅 <b>Управление расписанием</b>\nВыберите действие:",
        parse_mode="HTML",
        reply_markup=schedule_root_kb(),
    )


@router.callback_query(F.data == "tut:cal:open")
async def calendar_open_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    today = datetime.now(ZoneInfo(settings.timezone)).date()
    marked = await _marked_days_for_month(session, today.year, today.month, settings.timezone)
    kb = build_month_calendar(today.year, today.month, prefix="cal", marked_days=marked)
    await callback.message.edit_text(
        "📆 <b>Календарь занятий</b>\nТочкой (•) отмечены дни с уроками:",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("cal:nav:"))
async def calendar_nav_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    _, _, year_s, month_s = callback.data.split(":")
    year, month = int(year_s), int(month_s)
    marked = await _marked_days_for_month(session, year, month, settings.timezone)
    kb = build_month_calendar(year, month, prefix="cal", marked_days=marked)
    await callback.message.edit_reply_markup(reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith("cal:day:"))
async def calendar_day_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    day_iso = callback.data.split(":")[2]
    chosen = date.fromisoformat(day_iso)
    start_local = datetime.combine(chosen, datetime.min.time())
    end_local = start_local + timedelta(days=1)
    lessons = await get_lessons_in_range(
        session,
        to_utc_naive(start_local, settings.timezone),
        to_utc_naive(end_local, settings.timezone),
        statuses=("planned",),
    )

    header = f"📅 <b>Занятия на {chosen:%d.%m.%Y}:</b>"
    if not lessons:
        header += "\nНа этот день занятий нет."
    await callback.message.edit_text(
        header,
        parse_mode="HTML",
        reply_markup=day_lessons_kb(lessons, settings.timezone, back_cb="tut:cal:open"),
    )
    await callback.answer()


@router.callback_query(F.data.endswith(":ignore"))
async def calendar_ignore_cb(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(F.data == "tut:sched:week")
async def schedule_week_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    now_local = datetime.now(ZoneInfo(settings.timezone))
    start_local = datetime.combine(now_local.date(), datetime.min.time())
    end_local = start_local + timedelta(days=7)
    lessons = await get_lessons_in_range(
        session,
        to_utc_naive(start_local, settings.timezone),
        to_utc_naive(end_local, settings.timezone),
        statuses=("planned",),
    )
    header = "📋 <b>Расписание на ближайшие 7 дней:</b>"
    if not lessons:
        header += "\nЗанятий нет."
    await callback.message.edit_text(
        header,
        parse_mode="HTML",
        reply_markup=day_lessons_kb(lessons, settings.timezone, back_cb="tut:cal:open"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:lesson:"))
async def lesson_card_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
) -> None:
    lesson_id = int(callback.data.split(":")[2])
    lesson = await get_lesson_by_id(session, lesson_id)
    if lesson is None:
        await callback.answer("Урок не найден", show_alert=True)
        return

    dt_str = format_dt(lesson.scheduled_at, settings.timezone)
    topic_line = f"\n📝 Тема / ДЗ: {lesson.topic}" if lesson.topic else ""
    status_str = STATUS_LABELS.get(lesson.status, lesson.status)
    text = (
        f"📚 <b>Урок #{lesson.id}</b>\n"
        f"👤 Ученик: <b>{lesson.student.full_name}</b> (баланс: {format_lessons_word(lesson.student.lesson_balance)})\n"
        f"🕒 Время: {dt_str} ({lesson.duration_minutes} мин)\n"
        f"📌 Статус: {status_str}"
        f"{topic_line}"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=lesson_card_kb(lesson))
    await callback.answer()


# --- Complete / Cancel / Reschedule ---


@router.callback_query(F.data.startswith("tut:ls_done:") | F.data.startswith("post:complete:"))
async def complete_lesson_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    bot: Bot,
) -> None:
    lesson_id = int(callback.data.split(":")[2])
    lesson = await get_lesson_by_id(session, lesson_id)
    if lesson is None:
        await callback.answer("Урок не найден", show_alert=True)
        return
    if lesson.status != "planned":
        await callback.answer(f"Урок уже в статусе: {STATUS_LABELS.get(lesson.status, lesson.status)}", show_alert=True)
        return

    await complete_lesson(session, lesson, lesson.student, deduct=True)
    await notify_low_balance_if_needed(bot, session, lesson.student)

    balance_str = format_lessons_word(lesson.student.lesson_balance)
    await callback.message.edit_text(
        f"✅ Урок с учеником <b>{lesson.student.full_name}</b> отмечен как проведённый (-1 урок).\n"
        f"Текущий баланс: <b>{balance_str}</b>.",
        parse_mode="HTML",
    )
    await callback.answer("Списано 1 занятие")


@router.callback_query(F.data.startswith("tut:ls_cancel:") | F.data.startswith("post:cancel:"))
async def cancel_lesson_ask_deduct_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    lesson_id = int(callback.data.split(":")[2])
    lesson = await get_lesson_by_id(session, lesson_id)
    if lesson is None:
        await callback.answer("Урок не найден", show_alert=True)
        return
    if lesson.status != "planned":
        await callback.answer("Урок уже обработан", show_alert=True)
        return

    await callback.message.edit_text(
        f"❌ <b>Отмена урока</b> ({lesson.student.full_name})\n\n"
        "Списать урок со счёта ученика?",
        parse_mode="HTML",
        reply_markup=deduct_confirm_kb("cancel", lesson_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:ls_resched:") | F.data.startswith("post:resched:"))
async def resched_lesson_ask_deduct_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    lesson_id = int(callback.data.split(":")[2])
    lesson = await get_lesson_by_id(session, lesson_id)
    if lesson is None:
        await callback.answer("Урок не найден", show_alert=True)
        return
    if lesson.status != "planned":
        await callback.answer("Урок уже обработан", show_alert=True)
        return

    await callback.message.edit_text(
        f"📅 <b>Перенос урока</b> ({lesson.student.full_name})\n\n"
        "Списать перенесённый урок со счёта ученика?",
        parse_mode="HTML",
        reply_markup=deduct_confirm_kb("resched", lesson_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("deduct:cancel:"))
async def cancel_lesson_execute_cb(
    callback: CallbackQuery,
    session: AsyncSession,
    bot: Bot,
    settings: Settings,
) -> None:
    _, _, lesson_id_s, flag_s = callback.data.split(":")
    lesson_id = int(lesson_id_s)
    deduct = flag_s == "1"

    lesson = await get_lesson_by_id(session, lesson_id)
    if lesson is None or lesson.status != "planned":
        await callback.answer("Урок уже обработан", show_alert=True)
        return

    await cancel_lesson(session, lesson, lesson.student, deduct=deduct)
    if deduct:
        await notify_low_balance_if_needed(bot, session, lesson.student)

    if lesson.student.telegram_id:
        dt_str = format_dt(lesson.scheduled_at, lesson.student.timezone)
        deduct_note = " (урок списан с баланса)" if deduct else ""
        try:
            await bot.send_message(
                lesson.student.telegram_id,
                f"❌ Занятие <b>{dt_str}</b> отменено{deduct_note}.",
                parse_mode="HTML",
            )
        except Exception:
            pass

    deduct_txt = "со списанием (-1 урок)" if deduct else "без списания"
    await callback.message.edit_text(
        f"❌ Урок с учеником <b>{lesson.student.full_name}</b> отменён ({deduct_txt}).\n"
        f"Баланс: <b>{format_lessons_word(lesson.student.lesson_balance)}</b>.",
        parse_mode="HTML",
    )
    await callback.answer("Урок отменён")


@router.callback_query(F.data.startswith("deduct:resched:"))
async def resched_lesson_pick_date_cb(
    callback: CallbackQuery,
    state: FSMContext,
    settings: Settings,
) -> None:
    _, _, lesson_id_s, flag_s = callback.data.split(":")
    await state.set_state(RescheduleFSM.picking_date)
    await state.update_data(lesson_id=int(lesson_id_s), deduct=(flag_s == "1"))

    today = datetime.now(ZoneInfo(settings.timezone)).date()
    kb = build_month_calendar(today.year, today.month, prefix="resched_cal", include_quick_days=True)
    await callback.message.edit_text(
        "📅 Выберите <b>новую дату</b> для перенесённого урока:",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(RescheduleFSM.picking_date, F.data.startswith("resched_cal:nav:"))
async def resched_cal_nav_cb(callback: CallbackQuery) -> None:
    _, _, year_s, month_s = callback.data.split(":")
    kb = build_month_calendar(int(year_s), int(month_s), prefix="resched_cal", include_quick_days=True)
    await callback.message.edit_reply_markup(reply_markup=kb)
    await callback.answer()


@router.callback_query(RescheduleFSM.picking_date, F.data.startswith("resched_cal:day:"))
async def resched_cal_day_cb(callback: CallbackQuery, state: FSMContext) -> None:
    day_iso = callback.data.split(":")[2]
    await state.update_data(new_date=day_iso)
    await state.set_state(RescheduleFSM.entering_time)
    await callback.message.answer(
        f"Выбрана дата: <b>{date.fromisoformat(day_iso):%d.%m.%Y}</b>.\n"
        "Введите новое время начала в формате <code>ЧЧ:ММ</code> (например, <code>18:30</code>):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(RescheduleFSM.entering_time)
async def resched_time_msg(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
    settings: Settings,
) -> None:
    try:
        t_start = parse_hhmm(message.text or "")
    except ValueError:
        await message.answer("Введите время в формате <code>ЧЧ:ММ</code>, например <code>18:00</code>:", parse_mode="HTML")
        return

    data = await state.get_data()
    lesson = await get_lesson_by_id(session, data["lesson_id"])
    deduct: bool = data["deduct"]
    new_date = date.fromisoformat(data["new_date"])
    await state.clear()

    if lesson is None or lesson.status != "planned":
        await message.answer("Урок не найден или уже обработан.", reply_markup=tutor_main_menu())
        return

    old_dt_student = format_dt(lesson.scheduled_at, lesson.student.timezone)
    new_local = datetime.combine(new_date, t_start)
    new_utc = to_utc_naive(new_local, settings.timezone)

    new_lesson = await reschedule_lesson(session, lesson, lesson.student, new_utc, deduct=deduct, tutor_tz=settings.timezone)
    if deduct:
        await notify_low_balance_if_needed(bot, session, lesson.student)

    if lesson.student.telegram_id:
        new_dt_student = format_dt(new_lesson.scheduled_at, lesson.student.timezone)
        try:
            await bot.send_message(
                lesson.student.telegram_id,
                f"📅 Занятие с <b>{old_dt_student}</b> перенесено на <b>{new_dt_student}</b>.",
                parse_mode="HTML",
            )
        except Exception:
            pass

    deduct_txt = "со списанием (-1)" if deduct else "без списания"
    await message.answer(
        f"✅ Урок с <b>{lesson.student.full_name}</b> перенесён на {format_dt(new_lesson.scheduled_at, settings.timezone)} ({deduct_txt}).\n"
        f"Баланс: <b>{format_lessons_word(lesson.student.lesson_balance)}</b>.",
        parse_mode="HTML",
        reply_markup=tutor_main_menu(),
    )


# --- Topic / Homework ---


@router.callback_query(F.data.startswith("tut:ls_topic:"))
async def lesson_topic_start(callback: CallbackQuery, state: FSMContext) -> None:
    lesson_id = int(callback.data.split(":")[2])
    await state.set_state(TopicFSM.entering_topic)
    await state.update_data(lesson_id=lesson_id)
    await callback.message.answer(
        "Введите тему / домашнее задание к уроку (или <code>-</code> чтобы очистить):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(TopicFSM.entering_topic)
async def lesson_topic_save(message: Message, state: FSMContext, session: AsyncSession) -> None:
    raw = (message.text or "").strip()
    topic = None if raw in ("-", "") else raw
    data = await state.get_data()
    lesson = await get_lesson_by_id(session, data["lesson_id"])
    await state.clear()
    if lesson:
        lesson.topic = topic
        await session.flush()
    await message.answer("✅ Тема / ДЗ сохранены.", reply_markup=tutor_main_menu())


# --- Schedule Builder (Add single or recurring lessons) ---


@router.callback_query(F.data == "tut:sched:add")
async def sched_add_pick_student(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    students = await list_students(session, archived=False)
    if not students:
        await callback.answer("Сначала добавьте хотя бы одного ученика", show_alert=True)
        return
    await callback.message.edit_text(
        "➕ <b>Новое занятие / правило</b>\nВыберите ученика:",
        parse_mode="HTML",
        reply_markup=pick_student_for_schedule_kb(students),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sched_add:st:"))
async def sched_add_pick_recurrence(callback: CallbackQuery, state: FSMContext) -> None:
    student_id = int(callback.data.split(":")[2])
    await state.update_data(student_id=student_id, weekdays=[])
    await callback.message.edit_text(
        "Выберите тип расписания:",
        reply_markup=recurrence_type_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sched_add:rec:"))
async def sched_add_recurrence_chosen(
    callback: CallbackQuery,
    state: FSMContext,
    settings: Settings,
) -> None:
    rec_type = callback.data.split(":")[2]
    await state.update_data(recurrence_type=rec_type)

    if rec_type == "once":
        await state.set_state(ScheduleAddFSM.picking_date)
        today = datetime.now(ZoneInfo(settings.timezone)).date()
        kb = build_month_calendar(today.year, today.month, prefix="add_cal", include_quick_days=True)
        await callback.message.edit_text("Выберите дату разового занятия:", reply_markup=kb)
    elif rec_type in ("weekly", "biweekly"):
        await state.set_state(ScheduleAddFSM.picking_weekdays)
        await callback.message.edit_text(
            "Отметьте дни недели для занятий и нажмите <b>Готово ➡️</b>:",
            parse_mode="HTML",
            reply_markup=weekdays_picker_kb(set()),
        )
    elif rec_type == "every_n_days":
        await state.set_state(ScheduleAddFSM.entering_interval)
        await callback.message.answer(
            "Через сколько дней повторять занятие? Введите число (например, <code>3</code>):",
            parse_mode="HTML",
            reply_markup=cancel_reply_kb(),
        )
    await callback.answer()


@router.callback_query(ScheduleAddFSM.picking_date, F.data.startswith("add_cal:nav:"))
async def sched_add_cal_nav(callback: CallbackQuery) -> None:
    _, _, year_s, month_s = callback.data.split(":")
    kb = build_month_calendar(int(year_s), int(month_s), prefix="add_cal", include_quick_days=True)
    await callback.message.edit_reply_markup(reply_markup=kb)
    await callback.answer()


@router.callback_query(ScheduleAddFSM.picking_date, F.data.startswith("add_cal:day:"))
async def sched_add_cal_day(callback: CallbackQuery, state: FSMContext) -> None:
    day_iso = callback.data.split(":")[2]
    await state.update_data(chosen_date=day_iso)
    await state.set_state(ScheduleAddFSM.entering_time)
    await callback.message.answer(
        f"Дата: <b>{date.fromisoformat(day_iso):%d.%m.%Y}</b>.\n"
        "Введите время начала в формате <code>ЧЧ:ММ</code> (например, <code>18:00</code>):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.callback_query(ScheduleAddFSM.picking_weekdays, F.data.startswith("sched_add:wd:"))
async def sched_add_toggle_wd(callback: CallbackQuery, state: FSMContext) -> None:
    wd = int(callback.data.split(":")[2])
    data = await state.get_data()
    selected = set(data.get("weekdays", []))
    if wd in selected:
        selected.remove(wd)
    else:
        selected.add(wd)
    await state.update_data(weekdays=sorted(selected))
    await callback.message.edit_reply_markup(reply_markup=weekdays_picker_kb(selected))
    await callback.answer()


@router.callback_query(ScheduleAddFSM.picking_weekdays, F.data == "sched_add:wd_done")
async def sched_add_wd_done(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    selected_wds = sorted(data.get("weekdays", []))
    if not selected_wds:
        await callback.answer("Выберите хотя бы один день недели", show_alert=True)
        return
    await state.update_data(wd_queue=selected_wds, wd_times={})
    await state.set_state(ScheduleAddFSM.entering_time)
    first_day_name = WEEKDAY_SHORT_RU[selected_wds[0]]
    await callback.message.answer(
        f"Введите время начала для <b>{first_day_name}</b> в формате <code>ЧЧ:ММ</code> (например, <code>18:00</code>):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(ScheduleAddFSM.entering_interval)
async def sched_add_interval_msg(message: Message, state: FSMContext) -> None:
    try:
        interval = int((message.text or "").strip())
        if interval < 1 or interval > 90:
            raise ValueError
    except ValueError:
        await message.answer("Введите целое число дней от 1 до 90:")
        return

    await state.update_data(interval_days=interval)
    await state.set_state(ScheduleAddFSM.entering_time)
    await message.answer(
        f"Интервал: каждые {interval} дн. (начиная с сегодняшнего дня).\n"
        "Введите время начала в формате <code>ЧЧ:ММ</code> (например, <code>18:00</code>):",
        parse_mode="HTML",
    )


@router.message(ScheduleAddFSM.entering_time)
async def sched_add_time_msg(message: Message, state: FSMContext) -> None:
    try:
        t_start = parse_hhmm(message.text or "")
    except ValueError:
        await message.answer("Введите время в формате <code>ЧЧ:ММ</code>, например <code>18:00</code>:", parse_mode="HTML")
        return

    data = await state.get_data()
    wd_queue: list[int] = list(data.get("wd_queue") or [])
    if wd_queue:
        cur_wd = wd_queue.pop(0)
        wd_times: dict[str, str] = dict(data.get("wd_times") or {})
        wd_times[str(cur_wd)] = t_start.strftime("%H:%M")
        await state.update_data(wd_queue=wd_queue, wd_times=wd_times)
        if wd_queue:
            next_day_name = WEEKDAY_SHORT_RU[wd_queue[0]]
            await message.answer(
                f"Введите время начала для <b>{next_day_name}</b> в формате <code>ЧЧ:ММ</code> (например, <code>18:00</code>):",
                parse_mode="HTML",
            )
            return
    else:
        await state.update_data(start_time=t_start.strftime("%H:%M"))

    await state.set_state(ScheduleAddFSM.picking_duration)
    await message.answer("Выберите длительность занятия:", reply_markup=duration_picker_kb())


@router.callback_query(ScheduleAddFSM.picking_duration, F.data.startswith("sched_add:dur:"))
async def sched_add_finish(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
) -> None:
    duration = int(callback.data.split(":")[2])
    data = await state.get_data()
    await state.clear()

    student_id: int = data["student_id"]
    rec_type: str = data["recurrence_type"]

    if rec_type == "once":
        t_start = parse_hhmm(data["start_time"])
        chosen = date.fromisoformat(data["chosen_date"])
        utc_dt = to_utc_naive(datetime.combine(chosen, t_start), settings.timezone)
        await ensure_available(session, student_id, utc_dt, duration, settings.timezone)
        lesson = Lesson(
            student_id=student_id,
            scheduled_at=utc_dt,
            duration_minutes=duration,
            status="planned",
        )
        session.add(lesson)
        await session.flush()
        await callback.message.answer(
            f"✅ Разовое занятие добавлено на <b>{format_dt(utc_dt, settings.timezone)}</b> ({duration} мин).",
            parse_mode="HTML",
            reply_markup=tutor_main_menu(),
        )
    elif rec_type in ("weekly", "biweekly") and data.get("wd_times"):
        today_local = datetime.now(ZoneInfo(settings.timezone)).date()
        wd_times: dict[str, str] = data["wd_times"]
        total_created = 0
        summary_parts: list[str] = []
        for wd_str in sorted(wd_times.keys(), key=int):
            time_str = wd_times[wd_str]
            rule = ScheduleRule(
                student_id=student_id,
                recurrence_type=rec_type,
                weekdays=wd_str,
                start_time=time_str,
                duration_minutes=duration,
                start_date=today_local,
                is_active=True,
            )
            session.add(rule)
            await session.flush()
            created = await generate_lessons_for_rule(session, rule, settings.timezone, horizon_days=180, check_conflicts=True)
            total_created += len(created)
            summary_parts.append(f"{WEEKDAY_SHORT_RU[int(wd_str)]} в {time_str}")

        await callback.message.answer(
            "✅ Регулярное расписание создано ("
            + ", ".join(summary_parts)
            + f")!\nЗапланировано занятий на ближайшие 6 месяцев: <b>{total_created}</b>.",
            parse_mode="HTML",
            reply_markup=tutor_main_menu(),
        )
    else:
        today_local = datetime.now(ZoneInfo(settings.timezone)).date()
        start_time_str: str = data["start_time"]
        rule = ScheduleRule(
            student_id=student_id,
            recurrence_type=rec_type,
            weekdays=None,
            interval_days=data.get("interval_days"),
            start_time=start_time_str,
            duration_minutes=duration,
            start_date=today_local,
            is_active=True,
        )
        session.add(rule)
        await session.flush()
        created = await generate_lessons_for_rule(session, rule, settings.timezone, horizon_days=180, check_conflicts=True)
        await callback.message.answer(
            f"✅ Регулярное правило создано! Запланировано занятий на ближайшие 6 месяцев: <b>{len(created)}</b>.",
            parse_mode="HTML",
            reply_markup=tutor_main_menu(),
        )

    await callback.answer("Сохранено")

