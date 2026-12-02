from __future__ import annotations

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Lesson, Student, Transaction


def format_lessons_word(count: int) -> str:
    """Return Russian plural form for lessons count, e.g. '4 урока'."""
    n = abs(count) % 100
    if 11 <= n <= 19:
        word = "уроков"
    else:
        last = n % 10
        if last == 1:
            word = "урок"
        elif 2 <= last <= 4:
            word = "урока"
        else:
            word = "уроков"
    return f"{count} {word}"


async def add_payment(
    session: AsyncSession,
    student: Student,
    lessons_count: int,
    amount: Optional[int] = None,
    comment: Optional[str] = None,
) -> Transaction:
    """Credit lessons to student balance and record a payment transaction."""
    student.lesson_balance += lessons_count
    tx = Transaction(
        student_id=student.id,
        tx_type="payment",
        lessons_delta=lessons_count,
        amount=amount,
        comment=comment or "Оплата занятий",
    )
    session.add(tx)
    await session.flush()
    return tx


async def deduct_lesson(
    session: AsyncSession,
    student: Student,
    lesson: Optional[Lesson],
    comment: str = "Проведён урок",
) -> Transaction:
    """Deduct 1 lesson from student balance and record a transaction."""
    student.lesson_balance -= 1
    tx = Transaction(
        student_id=student.id,
        lesson_id=lesson.id if lesson else None,
        tx_type="lesson_deduction",
        lessons_delta=-1,
        comment=comment,
    )
    session.add(tx)
    await session.flush()
    return tx


async def adjust_balance(
    session: AsyncSession,
    student: Student,
    delta: int,
    comment: Optional[str] = None,
) -> Transaction:
    """Manually adjust student lesson balance."""
    student.lesson_balance += delta
    tx = Transaction(
        student_id=student.id,
        tx_type="manual_adjustment",
        lessons_delta=delta,
        comment=comment or "Ручная корректировка баланса",
    )
    session.add(tx)
    await session.flush()
    return tx

