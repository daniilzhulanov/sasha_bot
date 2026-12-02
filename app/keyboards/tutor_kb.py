from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.database.models import Lesson, ScheduleRule, Student
from app.utils.time import POPULAR_TIMEZONES, WEEKDAY_SHORT_RU, format_dt


def students_list_kb(students: list[Student], show_archived: bool = False) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for st in students:
        if st.lesson_balance <= 0:
            badge = f"⚠️ {st.lesson_balance}"
        elif st.lesson_balance == 1:
            badge = "🟡 1"
        else:
            badge = f"🟢 {st.lesson_balance}"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{st.full_name} ({badge} ур.)",
                    callback_data=f"tut:st:{st.id}",
                )
            ]
        )

    if not show_archived:
        rows.append([InlineKeyboardButton(text="➕ Добавить ученика", callback_data="tut:st_add")])
        rows.append([InlineKeyboardButton(text="🗄 Архив учеников", callback_data="tut:st_archive")])
    else:
        rows.append([InlineKeyboardButton(text="⬅️ Активные ученики", callback_data="tut:st_list")])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def student_card_kb(student: Student) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if student.board_url:
        rows.append([InlineKeyboardButton(text="🔗 Открыть доску", url=student.board_url)])

    rows.append(
        [
            InlineKeyboardButton(text="💳 Внести оплату", callback_data=f"tut:pay:{student.id}"),
            InlineKeyboardButton(text="🔔 Напомнить об оплате", callback_data=f"tut:remind:{student.id}"),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text="📅 Занятия и правила", callback_data=f"tut:st_sched:{student.id}"),
            InlineKeyboardButton(text="📜 История", callback_data=f"tut:st_hist:{student.id}"),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text="✏️ Доска", callback_data=f"tut:st_board:{student.id}"),
            InlineKeyboardButton(text="⚖️ Баланс ±", callback_data=f"tut:st_adj:{student.id}"),
        ]
    )
    rows.append([InlineKeyboardButton(text="⚙️ Доп. настройки", callback_data=f"tut:st_more:{student.id}")])
    rows.append([InlineKeyboardButton(text="⬅️ К списку учеников", callback_data="tut:st_list")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def student_more_settings_kb(student: Student) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    rows.append([InlineKeyboardButton(text="📊 Статистика ученика", callback_data=f"tut:student_stats:{student.id}")])
    if student.is_archived:
        rows.append([InlineKeyboardButton(text="♻️ Вернуть из архива", callback_data=f"tut:st_unarch:{student.id}")])
    else:
        rows.append([InlineKeyboardButton(text="🗄 В архив", callback_data=f"tut:st_arch:{student.id}")])

    if student.telegram_id:
        rows.append([InlineKeyboardButton(text="🔌 Отвязать TG", callback_data=f"tut:st_unlink:{student.id}")])

    rows.append([InlineKeyboardButton(text="🗑 Удалить ученика", callback_data=f"tut:st_del:{student.id}")])
    rows.append([InlineKeyboardButton(text="⬅️ К ученику", callback_data=f"tut:st:{student.id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def payment_count_kb(student_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="+1 урок", callback_data=f"tut:pay_cnt:{student_id}:1"),
                InlineKeyboardButton(text="+4 урока", callback_data=f"tut:pay_cnt:{student_id}:4"),
            ],
            [
                InlineKeyboardButton(text="+8 уроков", callback_data=f"tut:pay_cnt:{student_id}:8"),
                InlineKeyboardButton(text="+10 уроков", callback_data=f"tut:pay_cnt:{student_id}:10"),
            ],
            [InlineKeyboardButton(text="⌨️ Ввести число", callback_data=f"tut:pay_custom:{student_id}")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"tut:st:{student_id}")],
        ]
    )


def payments_menu_kb(low_balance_students: list[Student]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for st in low_balance_students:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"💳 {st.full_name} ({st.lesson_balance} ур.)",
                    callback_data=f"tut:pay:{st.id}",
                ),
                InlineKeyboardButton(
                    text="🔔 Напомнить",
                    callback_data=f"tut:remind:{st.id}",
                ),
            ]
        )
    rows.append([InlineKeyboardButton(text="👥 Выбрать любого ученика", callback_data="tut:st_list")])
    rows.append([InlineKeyboardButton(text="📊 Статистика", callback_data="tut:stats:month")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def stats_period_kb(active_period: str) -> InlineKeyboardMarkup:
    periods = [
        ("week", "За 7 дней"),
        ("month", "За 30 дней"),
        ("all", "За всё время"),
    ]
    buttons = [
        InlineKeyboardButton(
            text=f"• {label}" if key == active_period else label,
            callback_data=f"tut:stats:{key}",
        )
        for key, label in periods
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def timezone_picker_kb(prefix: str, cancel_cb: str = "tut:st_list") -> InlineKeyboardMarkup:
    # POPULAR_TIMEZONES: [-3, -2, -1], [0], [+1..+3], [+4..+6], [+7..+9]
    neg = [InlineKeyboardButton(text=lbl, callback_data=f"{prefix}:pick:{iana}") for lbl, iana in POPULAR_TIMEZONES[:3]]
    msk = [InlineKeyboardButton(text=POPULAR_TIMEZONES[3][0], callback_data=f"{prefix}:pick:{POPULAR_TIMEZONES[3][1]}")]
    pos1 = [InlineKeyboardButton(text=lbl, callback_data=f"{prefix}:pick:{iana}") for lbl, iana in POPULAR_TIMEZONES[4:7]]
    pos2 = [InlineKeyboardButton(text=lbl, callback_data=f"{prefix}:pick:{iana}") for lbl, iana in POPULAR_TIMEZONES[7:10]]
    pos3 = [InlineKeyboardButton(text=lbl, callback_data=f"{prefix}:pick:{iana}") for lbl, iana in POPULAR_TIMEZONES[10:13]]
    rows = [
        neg,
        msk,
        pos1,
        pos2,
        pos3,
        [InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_cb)],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def schedule_root_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📆 Календарь", callback_data="tut:cal:open"),
                InlineKeyboardButton(text="📋 На 7 дней", callback_data="tut:sched:week"),
            ],
            [InlineKeyboardButton(text="➕ Добавить занятие / правило", callback_data="tut:sched:add")],
        ]
    )


def day_lessons_kb(lessons: list[Lesson], tutor_tz: str, back_cb: str = "tut:cal:open") -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for lesson in lessons:
        st_name = lesson.student.full_name if lesson.student else f"#{lesson.student_id}"
        time_str = format_dt(lesson.scheduled_at, tutor_tz)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{time_str} — {st_name}",
                    callback_data=f"tut:lesson:{lesson.id}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="➕ Добавить занятие", callback_data="tut:sched:add")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_cb)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def lesson_card_kb(lesson: Lesson) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if lesson.status == "planned":
        rows.append(
            [
                InlineKeyboardButton(text="✅ Проведён (-1)", callback_data=f"tut:ls_done:{lesson.id}"),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(text="❌ Отменить", callback_data=f"tut:ls_cancel:{lesson.id}"),
                InlineKeyboardButton(text="📅 Перенести", callback_data=f"tut:ls_resched:{lesson.id}"),
            ]
        )
    rows.append([InlineKeyboardButton(text="👤 Карточка ученика", callback_data=f"tut:st:{lesson.student_id}")])
    rows.append([InlineKeyboardButton(text="⬅️ К календарю", callback_data="tut:cal:open")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def post_lesson_prompt_kb(lesson_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Проведён (-1 урок)", callback_data=f"post:complete:{lesson_id}")],
            [
                InlineKeyboardButton(text="❌ Отменить", callback_data=f"post:cancel:{lesson_id}"),
                InlineKeyboardButton(text="📅 Перенести", callback_data=f"post:resched:{lesson_id}"),
            ],
        ]
    )


def deduct_confirm_kb(action: str, lesson_id: int) -> InlineKeyboardMarkup:
    """Ask tutor whether to deduct a lesson on cancel or reschedule.

    action: 'cancel' | 'resched'
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, списать (-1 урок)",
                    callback_data=f"deduct:{action}:{lesson_id}:1",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Нет, не списывать",
                    callback_data=f"deduct:{action}:{lesson_id}:0",
                )
            ],
        ]
    )


def pick_student_for_schedule_kb(students: list[Student]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=st.full_name, callback_data=f"sched_add:st:{st.id}")]
        for st in students
    ]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="tut:cal:open")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def recurrence_type_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="1️⃣ Разовое занятие", callback_data="sched_add:rec:once")],
            [InlineKeyboardButton(text="🔁 Каждую неделю (по дням)", callback_data="sched_add:rec:weekly")],
            [InlineKeyboardButton(text="🔂 Раз в 2 недели", callback_data="sched_add:rec:biweekly")],
            [InlineKeyboardButton(text="🗓 Каждые N дней", callback_data="sched_add:rec:every_n_days")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="tut:cal:open")],
        ]
    )


def weekdays_picker_kb(selected: set[int]) -> InlineKeyboardMarkup:
    row1 = []
    row2 = []
    for idx, label in enumerate(WEEKDAY_SHORT_RU):
        mark = "✅ " if idx in selected else ""
        btn = InlineKeyboardButton(text=f"{mark}{label}", callback_data=f"sched_add:wd:{idx}")
        if idx < 4:
            row1.append(btn)
        else:
            row2.append(btn)
    rows = [row1, row2]
    if selected:
        rows.append([InlineKeyboardButton(text="Готово ➡️", callback_data="sched_add:wd_done")])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="tut:cal:open")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def duration_picker_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="45 мин", callback_data="sched_add:dur:45"),
                InlineKeyboardButton(text="60 мин", callback_data="sched_add:dur:60"),
                InlineKeyboardButton(text="90 мин", callback_data="sched_add:dur:90"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="tut:cal:open")],
        ]
    )


def student_schedule_kb(student_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить занятие", callback_data=f"sched_add:st:{student_id}")],
            [InlineKeyboardButton(text="✏️ Редактирование расписания", callback_data=f"tut:st_sched_edit:{student_id}")],
            [InlineKeyboardButton(text="⬅️ К ученику", callback_data=f"tut:st:{student_id}")],
        ]
    )


def student_schedule_edit_kb(
    student_id: int,
    rules: list[ScheduleRule],
    lessons: list[Lesson],
    tutor_tz: str,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for rule in rules:
        if rule.recurrence_type == "weekly":
            wds = ", ".join(WEEKDAY_SHORT_RU[int(x)] for x in (rule.weekdays or "").split(",") if x)
            desc = f"Еженед. ({wds}) {rule.start_time}"
        elif rule.recurrence_type == "biweekly":
            wds = ", ".join(WEEKDAY_SHORT_RU[int(x)] for x in (rule.weekdays or "").split(",") if x)
            desc = f"Раз в 2 нед. ({wds}) {rule.start_time}"
        else:
            desc = f"Каждые {rule.interval_days} дн. {rule.start_time}"
        rows.append(
            [InlineKeyboardButton(text=f"🔁 Правило: {desc}", callback_data=f"tut:rule:{rule.id}:{student_id}")]
        )

    for ls in lessons:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"✏️ {format_dt(ls.scheduled_at, tutor_tz)} (перенос / отмена)",
                    callback_data=f"tut:lesson:{ls.id}",
                )
            ]
        )

    rows.append([InlineKeyboardButton(text="⬅️ Назад к расписанию", callback_data=f"tut:st_sched:{student_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def rule_card_kb(rule_id: int, student_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Редактировать (день / время)", callback_data=f"tut:rule_edit:{rule_id}:{student_id}")],
            [InlineKeyboardButton(text="🗑 Удалить правило", callback_data=f"tut:rule_del:{rule_id}:{student_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"tut:st_sched_edit:{student_id}")],
        ]
    )


def rule_edit_weekday_kb(rule_id: int, student_id: int) -> InlineKeyboardMarkup:
    row1 = [
        InlineKeyboardButton(text=WEEKDAY_SHORT_RU[i], callback_data=f"rule_ed:wd:{i}")
        for i in range(4)
    ]
    row2 = [
        InlineKeyboardButton(text=WEEKDAY_SHORT_RU[i], callback_data=f"rule_ed:wd:{i}")
        for i in range(4, 7)
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            row1,
            row2,
            [InlineKeyboardButton(text="⏭ Оставить текущий день", callback_data="rule_ed:keep_wd")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"tut:rule:{rule_id}:{student_id}")],
        ]
    )


def tutor_settings_kb(auto_pay_remind: bool) -> InlineKeyboardMarkup:
    toggle_label = "🔔 Авто-напоминание об оплате: ВКЛ" if auto_pay_remind else "🔕 Авто-напоминание об оплате: ВЫКЛ"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💳 Изменить реквизиты оплаты", callback_data="tut:set_pay_details")],
            [InlineKeyboardButton(text="⏰ Время напоминания до урока", callback_data="tut:set_remind_min")],
            [InlineKeyboardButton(text="🌅 Время ежедневной сводки", callback_data="tut:set_summary_time")],
            [InlineKeyboardButton(text=toggle_label, callback_data="tut:toggle_auto_pay")],
            [InlineKeyboardButton(text="🏖 Отпуск / каникулы", callback_data="tut:vacations")],
            [InlineKeyboardButton(text="💾 Резервная копия базы", callback_data="tut:backup")],
        ]
    )

