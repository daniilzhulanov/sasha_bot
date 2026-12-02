from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.types import BufferedInputFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.config import Settings
from app.database.models import Lesson, Student, DailySummaryDelivery
from app.database.repo import get_or_create_tutor_settings
from app.keyboards.tutor_kb import post_lesson_prompt_kb
from app.services.billing import format_lessons_word
from app.services.schedule import sync_all_active_rules
from app.utils.time import format_dt, format_time, to_utc_naive, parse_hhmm

logger = logging.getLogger(__name__)


async def send_payment_reminder_to_student(
    bot: Bot,
    student: Student,
    payment_details: str | None,
    custom_prefix: str | None = None,
) -> bool:
    """Send a payment reminder to a student if they have a linked Telegram ID."""
    if not student.telegram_id:
        return False

    balance_str = format_lessons_word(student.lesson_balance)
    if custom_prefix:
        text = f"{custom_prefix}\nТекущий баланс: <b>{balance_str}</b>."
    elif student.lesson_balance == 1:
        text = (
            "💳 <b>Напоминание об оплате</b>\n"
            "У вас остался <b>1 оплаченный урок</b>. Не забудьте пополнить баланс перед следующим занятием."
        )
    elif student.lesson_balance <= 0:
        text = (
            "⚠️ <b>Напоминание об оплате</b>\n"
            f"Оплаченные уроки закончились (текущий баланс: <b>{balance_str}</b>). "
            "Пожалуйста, оплатите следующие занятия."
        )
    else:
        text = (
            "💳 <b>Напоминание об оплате</b>\n"
            f"Ваш текущий баланс: <b>{balance_str}</b>."
        )

    if payment_details:
        text += f"\n\n<b>Реквизиты для оплаты:</b>\n{payment_details}"

    try:
        await bot.send_message(student.telegram_id, text, parse_mode="HTML")
        return True
    except Exception as exc:
        logger.warning("Failed to send payment reminder to student %s: %s", student.id, exc)
        return False


async def notify_low_balance_if_needed(
    bot: Bot,
    session: AsyncSession,
    student: Student,
) -> None:
    """Send automatic payment reminder when student balance drops to 1 or <= 0."""
    tutor_cfg = await get_or_create_tutor_settings(session)
    if not tutor_cfg.auto_payment_reminder_enabled:
        return
    if student.lesson_balance <= 1:
        await send_payment_reminder_to_student(bot, student, tutor_cfg.payment_details)


async def run_notification_tick(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Periodic job: send pre-lesson reminders and post-lesson deduction prompts."""
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)

    async with session_factory() as session:
        tutor_cfg = await get_or_create_tutor_settings(session)
        await send_day_before_payment_reminders(bot, session, tutor_cfg, now_utc)
        await send_daily_summary(bot, session, settings, now_utc)
        remind_before = timedelta(minutes=tutor_cfg.reminder_minutes_before)
        remind_window_end = now_utc + remind_before + timedelta(seconds=30)

        # 1. Pre-lesson reminders (planned lessons starting within `reminder_minutes_before`)
        stmt_pre = (
            select(Lesson)
            .options(selectinload(Lesson.student))
            .where(
                Lesson.status == "planned",
                Lesson.scheduled_at > now_utc,
                Lesson.scheduled_at <= remind_window_end,
            )
        )
        pre_lessons = (await session.execute(stmt_pre)).scalars().all()
        for lesson in pre_lessons:
            student = lesson.student
            if student.is_archived:
                continue

            mins_left = max(1, int((lesson.scheduled_at - now_utc).total_seconds() // 60))

            # Student reminder: plain reminder without board/meeting links
            if lesson.student_reminded_at is None and student.telegram_id:
                st_time = format_time(lesson.scheduled_at, student.timezone)
                msg = f"⏰ Напоминание: у вас урок через {mins_left} мин. (в {st_time})."
                try:
                    await bot.send_message(student.telegram_id, msg)
                    lesson.student_reminded_at = now_utc
                except Exception as exc:
                    logger.warning("Failed pre-lesson reminder to student %s: %s", student.id, exc)

            # Tutor reminder: student name + current balance only
            if lesson.tutor_reminded_at is None:
                tut_time = format_time(lesson.scheduled_at, settings.timezone)
                balance_str = format_lessons_word(student.lesson_balance)
                tut_msg = (
                    f"⏰ Урок через {mins_left} мин. (в {tut_time})\n"
                    f"Ученик: <b>{student.full_name}</b>\n"
                    f"Баланс: <b>{balance_str}</b>"
                )
                for tutor_id in settings.tutor_ids:
                    try:
                        await bot.send_message(tutor_id, tut_msg, parse_mode="HTML")
                    except Exception as exc:
                        logger.warning("Failed pre-lesson reminder to tutor %s: %s", tutor_id, exc)
                lesson.tutor_reminded_at = now_utc

        # 2. Post-lesson deduction prompts & repeat reminders for tutor
        stmt_post = (
            select(Lesson)
            .options(selectinload(Lesson.student))
            .where(
                Lesson.status == "planned",
                Lesson.scheduled_at <= now_utc,
            )
        )
        post_lessons = (await session.execute(stmt_post)).scalars().all()
        repeat_interval = timedelta(minutes=tutor_cfg.post_lesson_remind_interval_minutes)

        for lesson in post_lessons:
            lesson_end = lesson.scheduled_at + timedelta(minutes=lesson.duration_minutes)
            if lesson_end > now_utc:
                continue

            should_send = False
            is_repeat = False
            if lesson.post_lesson_prompt_sent_at is None:
                should_send = True
            elif (
                lesson.post_lesson_reminded_count < 5
                and now_utc - lesson.post_lesson_prompt_sent_at >= repeat_interval
            ):
                should_send = True
                is_repeat = True

            if not should_send:
                continue

            dt_str = format_dt(lesson.scheduled_at, settings.timezone)
            prefix = "🔔 <b>Повторное напоминание о списании</b>" if is_repeat else "📝 <b>Урок завершился</b>"
            text = (
                f"{prefix}\n"
                f"Ученик: <b>{lesson.student.full_name}</b>\n"
                f"Время: {dt_str}\n"
                f"Текущий баланс: <b>{format_lessons_word(lesson.student.lesson_balance)}</b>\n\n"
                "Отметьте результат занятия:"
            )
            sent_any = False
            for tutor_id in settings.tutor_ids:
                try:
                    await bot.send_message(
                        tutor_id,
                        text,
                        parse_mode="HTML",
                        reply_markup=post_lesson_prompt_kb(lesson.id),
                    )
                    sent_any = True
                except Exception as exc:
                    logger.warning("Failed post-lesson prompt to tutor %s: %s", tutor_id, exc)

            if sent_any:
                lesson.post_lesson_prompt_sent_at = now_utc
                if is_repeat:
                    lesson.post_lesson_reminded_count += 1

        await session.commit()


async def run_daily_schedule_sync(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Keep recurring lessons populated 60 days ahead."""
    async with session_factory() as session:
        created = await sync_all_active_rules(session, settings.timezone, horizon_days=180)
        await session.commit()
        if created:
            logger.info("Daily schedule sync created %d lessons", created)


async def send_day_before_payment_reminders(bot, session, tutor_cfg, now_utc):
    if not tutor_cfg.auto_payment_reminder_enabled:
        return
    lessons = (await session.scalars(select(Lesson).options(selectinload(Lesson.student)).where(
        Lesson.status == "planned", Lesson.scheduled_at > now_utc,
        Lesson.scheduled_at <= now_utc + timedelta(hours=24),
    ).order_by(Lesson.scheduled_at, Lesson.id))).all()
    seen = set()
    for lesson in lessons:
        if lesson.student_id in seen:
            continue
        seen.add(lesson.student_id)
        student = lesson.student
        if student.is_archived or student.lesson_balance > 0 or lesson.payment_reminded_at is not None:
            continue
        sent = await send_payment_reminder_to_student(
            bot, student, tutor_cfg.payment_details,
            custom_prefix=(f"💳 Скоро наше занятие: {format_dt(lesson.scheduled_at, student.timezone)}. "
                           "Пожалуйста, пополните баланс перед уроком, когда будет удобно."),
        )
        if sent:
            lesson.payment_reminded_at = now_utc


async def send_daily_summary(bot, session, settings, now_utc):
    moscow = now_utc.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Moscow"))
    cfg = await get_or_create_tutor_settings(session)
    summary_time = parse_hhmm(cfg.daily_summary_time)
    if (moscow.hour, moscow.minute) < (summary_time.hour, summary_time.minute):
        return
    day = moscow.date()
    start = to_utc_naive(datetime.combine(day, datetime.min.time()), "Europe/Moscow")
    lessons = (await session.scalars(select(Lesson).options(selectinload(Lesson.student)).where(
        Lesson.status == "planned", Lesson.scheduled_at >= start,
        Lesson.scheduled_at < start + timedelta(days=1),
    ).order_by(Lesson.scheduled_at, Lesson.id))).all()
    lines = [f"🌅 Расписание на {day:%d.%m.%Y} (МСК)"]
    for lesson in lessons:
        if not lesson.student.is_archived:
            lines.append(f"{format_time(lesson.scheduled_at, 'Europe/Moscow')} — {lesson.student.full_name} "
                         f"({lesson.duration_minutes} мин), баланс: {format_lessons_word(lesson.student.lesson_balance)}")
    if len(lines) == 1:
        lines.append("Сегодня занятий нет.")
    text = "\n".join(lines)
    for tutor_id in settings.tutor_ids:
        if await session.get(DailySummaryDelivery, (tutor_id, day)):
            continue
        try:
            if len(text) <= 4000:
                await bot.send_message(tutor_id, text, parse_mode=None)
            else:
                await bot.send_document(tutor_id, BufferedInputFile(text.encode("utf-8"), filename="schedule.txt"), caption=lines[0])
        except Exception as exc:
            logger.warning("Failed daily summary to tutor %s: %s", tutor_id, exc)
        else:
            session.add(DailySummaryDelivery(tutor_id=tutor_id, day=day))
            await session.flush()

