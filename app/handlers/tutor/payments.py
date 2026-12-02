from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.repo import (
    get_or_create_tutor_settings,
    get_student_by_id,
    list_low_balance_students,
)
from app.keyboards.common import cancel_reply_kb, tutor_main_menu
from app.keyboards.tutor_kb import payment_count_kb, payments_menu_kb, student_card_kb
from app.services.billing import add_payment, format_lessons_word
from app.services.notifications import send_payment_reminder_to_student

router = Router(name="tutor_payments")


class PaymentFSM(StatesGroup):
    lessons_count = State()
    amount = State()
    comment = State()


@router.message(F.text == "💳 Оплаты")
async def payments_menu(message: Message, session: AsyncSession) -> None:
    low = await list_low_balance_students(session, threshold=1)
    if low:
        text = (
            "💳 <b>Оплаты и балансы</b>\n\n"
            "Ученики с низким или нулевым балансом (≤ 1 урока):"
        )
    else:
        text = (
            "💳 <b>Оплаты и балансы</b>\n\n"
            "Все активные ученики имеют запас оплаченных уроков (> 1)."
        )
    await message.answer(text, parse_mode="HTML", reply_markup=payments_menu_kb(low))


@router.callback_query(F.data.startswith("tut:pay:"))
async def payment_start_cb(callback: CallbackQuery, session: AsyncSession) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return

    await callback.message.edit_text(
        f"💳 <b>Внесение оплаты — {student.full_name}</b>\n"
        f"Текущий баланс: <b>{format_lessons_word(student.lesson_balance)}</b>\n\n"
        "Выберите количество оплаченных уроков:",
        parse_mode="HTML",
        reply_markup=payment_count_kb(student_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:pay_cnt:"))
async def payment_quick_count_cb(callback: CallbackQuery, state: FSMContext) -> None:
    _, _, student_id_str, cnt_str = callback.data.split(":")
    student_id = int(student_id_str)
    count = int(cnt_str)
    await state.set_state(PaymentFSM.amount)
    await state.update_data(student_id=student_id, lessons_count=count)
    await callback.message.answer(
        f"Выбрано уроков: <b>+{count}</b>.\n"
        "Введите <b>сумму оплаты</b> в BYN (бунах) (или <code>-</code> чтобы пропустить):",
        parse_mode="HTML",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tut:pay_custom:"))
async def payment_custom_count_cb(callback: CallbackQuery, state: FSMContext) -> None:
    student_id = int(callback.data.split(":")[2])
    await state.set_state(PaymentFSM.lessons_count)
    await state.update_data(student_id=student_id)
    await callback.message.answer(
        "Введите количество оплаченных уроков (целое положительное число):",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(PaymentFSM.lessons_count)
async def payment_custom_count_msg(message: Message, state: FSMContext) -> None:
    try:
        count = int((message.text or "").strip())
        if count <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите положительное целое число (например, 6):")
        return

    await state.update_data(lessons_count=count)
    await state.set_state(PaymentFSM.amount)
    await message.answer(
        f"Выбрано уроков: <b>+{count}</b>.\n"
        "Введите <b>сумму оплаты</b> в BYN (бунах) (или <code>-</code> чтобы пропустить):",
        parse_mode="HTML",
    )


@router.message(PaymentFSM.amount)
async def payment_amount_msg(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    amount = None
    if raw not in ("-", ""):
        try:
            amount = int(raw.replace(" ", ""))
            if amount < 0:
                raise ValueError
        except ValueError:
            await message.answer("Введите сумму числом (например, 6000) или <code>-</code>:", parse_mode="HTML")
            return

    await state.update_data(amount=amount)
    await state.set_state(PaymentFSM.comment)
    await message.answer("Введите комментарий к оплате (или <code>-</code> чтобы пропустить):", parse_mode="HTML")


@router.message(PaymentFSM.comment)
async def payment_finish_msg(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
) -> None:
    raw = (message.text or "").strip()
    comment = None if raw in ("-", "") else raw
    data = await state.get_data()
    student = await get_student_by_id(session, data["student_id"])
    await state.clear()

    if student is None:
        await message.answer("Ученик не найден.", reply_markup=tutor_main_menu())
        return

    lessons_count: int = data["lessons_count"]
    amount: int | None = data.get("amount")
    await add_payment(session, student, lessons_count, amount=amount, comment=comment)

    balance_str = format_lessons_word(student.lesson_balance)
    amount_line = f"\nСумма: {amount} BYN" if amount else ""
    await message.answer(
        f"✅ Оплата внесена для <b>{student.full_name}</b>: +{lessons_count} ур.{amount_line}\n"
        f"Новый баланс: <b>{balance_str}</b>",
        parse_mode="HTML",
        reply_markup=tutor_main_menu(),
    )

    if student.telegram_id:
        try:
            await bot.send_message(
                student.telegram_id,
                f"✅ <b>Оплата зачислена:</b> +{format_lessons_word(lessons_count)}.\n"
                f"Ваш текущий баланс: <b>{balance_str}</b>.",
                parse_mode="HTML",
            )
        except Exception:
            pass

    await message.answer(
        f"Карточка ученика <b>{student.full_name}</b>:",
        parse_mode="HTML",
        reply_markup=student_card_kb(student),
    )


@router.callback_query(F.data.startswith("tut:remind:"))
async def manual_remind_cb(callback: CallbackQuery, session: AsyncSession, bot: Bot) -> None:
    student_id = int(callback.data.split(":")[2])
    student = await get_student_by_id(session, student_id)
    if student is None:
        await callback.answer("Ученик не найден", show_alert=True)
        return
    if not student.telegram_id:
        await callback.answer("Ученик ещё не подключился к боту", show_alert=True)
        return

    tutor_cfg = await get_or_create_tutor_settings(session)
    sent = await send_payment_reminder_to_student(bot, student, tutor_cfg.payment_details)
    if sent:
        await callback.answer(f"Напоминание отправлено ({student.full_name})", show_alert=True)
    else:
        await callback.answer("Не удалось отправить сообщение ученику", show_alert=True)

