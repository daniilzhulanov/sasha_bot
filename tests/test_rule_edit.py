from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.handlers.tutor.students import (
    delete_student_rule_confirm_cb,
    rule_card_cb,
    rule_edit_time_save,
)


@pytest.mark.asyncio
async def test_delete_requires_confirmation():
    rule = SimpleNamespace(is_active=True, student_id=2)
    session = AsyncMock()
    session.get.return_value = rule
    callback = SimpleNamespace(data='tut:rule_del:1:2', message=AsyncMock(), answer=AsyncMock())
    await delete_student_rule_confirm_cb(callback, session, AsyncMock())
    assert rule.is_active
    session.execute.assert_not_called()
    buttons = callback.message.edit_text.call_args.kwargs['reply_markup'].inline_keyboard
    assert buttons[0][0].callback_data == 'tut:rule_del_ok:1:2'
    assert buttons[1][0].callback_data == 'tut:rule:1:2'


@pytest.mark.asyncio
async def test_cancel_edit_clears_state():
    rule = SimpleNamespace(is_active=True, student_id=2, recurrence_type='weekly', weekdays='0', start_time='12:00', duration_minutes=60)
    session = AsyncMock()
    session.get.return_value = rule
    state = AsyncMock()
    callback = SimpleNamespace(data='tut:rule:1:2', message=AsyncMock(), answer=AsyncMock())
    await rule_card_cb(callback, session, state)
    state.clear.assert_awaited_once()


@pytest.mark.asyncio
async def test_change_day_keep_time():
    state = AsyncMock()
    state.get_data.return_value = dict(rule_id=1, student_id=2, start_time='12:00', new_weekdays='3')
    session = AsyncMock()
    session.get.return_value = SimpleNamespace(is_active=True, student_id=2)
    message = SimpleNamespace(text='-', answer=AsyncMock())
    with patch('app.handlers.tutor.students.update_rule_and_regenerate', new_callable=AsyncMock) as update:
        update.return_value = []
        await rule_edit_time_save(message, state, session, SimpleNamespace(timezone='Europe/Moscow'))
    assert update.call_args.kwargs['new_weekdays'] == '3'
    assert update.call_args.kwargs['new_start_time'] == '12:00'


@pytest.mark.asyncio
async def test_invalid_time_does_not_save():
    state = AsyncMock()
    state.get_data.return_value = dict(start_time='12:00')
    session = AsyncMock()
    message = SimpleNamespace(text='25:90', answer=AsyncMock())
    await rule_edit_time_save(message, state, session, SimpleNamespace(timezone='Europe/Moscow'))
    state.clear.assert_not_called()
    session.get.assert_not_called()
