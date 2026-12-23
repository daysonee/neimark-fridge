import asyncio
from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pytest
from aiogram import Bot, Dispatcher
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Chat, Message, Update, User
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Debt, Notification
from backend.modules.ai.schemas import ImageProductDraft, ProductDraft
from backend.modules.debts.schemas import DebtReturnCreate
from backend.modules.debts.service import request_debt_return
from backend.modules.notifications.delivery import claim_notifications
from bot import handlers
from bot.api_client import BackendClient
from bot.handlers.actions import handle_debt_return_action
from bot.handlers.recognition import (
    handle_draft_cancel,
    handle_draft_confirm,
    handle_photo_recognition,
    handle_text_recognition,
)
from bot.main import create_dispatcher
from bot.notifications import deliver_pending_notifications

USER = User(id=10, first_name="Иван", is_bot=False)


def test_return_notification_shows_requested_quantity() -> None:
    session = AsyncMock(spec=AsyncSession)
    session.scalar.return_value = Debt(
        id=7,
        debtor_id=9,
        creditor_id=10,
        unit="pcs",
        product_name="Яйца",
        remaining_quantity=Decimal(10),
        status="active",
        returns=[],
    )
    with (
        patch("backend.modules.debts.service.notify_user") as notify,
        patch("backend.modules.debts.service.commit_debt"),
    ):
        asyncio.run(
            request_debt_return(
                session, 9, 7, DebtReturnCreate(quantity=Decimal("3.000")), uuid4()
            )
        )
    sent = notify.await_args
    assert sent is not None and "3 шт" in sent.args[4]


def test_return_notification_keyboard() -> None:
    notification = Notification(
        id=1,
        user_id=10,
        event_type="debt.return_requested",
        entity_id=7,
        deduplication_key="debt.return_requested:7:10:22",
        message="10 шт",
        created_at=datetime.now(UTC),
        attempts=0,
    )
    session = AsyncMock(spec=AsyncSession)
    session.execute.return_value = Mock()
    session.execute.return_value.all.return_value = [(notification, 100)]
    api = AsyncMock(spec=BackendClient)
    api.claim_notifications.return_value = asyncio.run(claim_notifications(session))
    bot = AsyncMock()
    asyncio.run(deliver_pending_notifications(bot, api))
    sent = bot.send_message.await_args
    assert sent is not None
    buttons = sent.kwargs["reply_markup"].inline_keyboard[0]
    assert [b.callback_data for b in buttons] == [
        "debt_return:confirm:7:22",
        "debt_return:reject:7:22",
    ]


@pytest.mark.parametrize("action", ["confirm", "reject"])
@pytest.mark.parametrize("suffix", ["", ":21", ":22"])
def test_return_only_resolves_matching_pending_request(
    action: str, suffix: str
) -> None:
    api = AsyncMock(spec=BackendClient)
    api.authenticate_user.return_value = SimpleNamespace(access_token="jwt")
    api.get_debt.return_value = SimpleNamespace(
        returns=[
            SimpleNamespace(id=21, status="rejected"),
            SimpleNamespace(id=22, status="pending"),
        ]
    )
    api.confirm_debt_return.return_value = SimpleNamespace(
        remaining_quantity=Decimal(0), unit="pcs"
    )
    callback = AsyncMock(data=f"debt_return:{action}:7{suffix}", from_user=USER)
    asyncio.run(handle_debt_return_action(callback, api))
    if suffix != ":22":
        api.confirm_debt_return.assert_not_awaited()
        api.reject_debt_return.assert_not_awaited()
        answer = callback.answer.await_args
        assert answer is not None and answer.kwargs["show_alert"]
    elif action == "confirm":
        api.confirm_debt_return.assert_awaited_once_with("jwt", 7, 22)
    else:
        api.reject_debt_return.assert_awaited_once_with("jwt", 7, 22)


@pytest.fixture
def dispatcher(monkeypatch: pytest.MonkeyPatch) -> Dispatcher:
    # Каждый роутер Aiogram можно подключить только к одному диспетчеру.
    for name in ("menu_router", "actions_router", "recognition_router", "start_router"):
        monkeypatch.setattr(handlers, name, deepcopy(getattr(handlers, name)))
    return create_dispatcher(AsyncMock(spec=BackendClient), "")


def test_block_command_and_callback_are_private(dispatcher: Dispatcher) -> None:
    api = AsyncMock(spec=BackendClient)
    api.authenticate_user.return_value = SimpleNamespace(
        access_token="jwt", user=SimpleNamespace(room="412", id=10)
    )
    api.get_current_fridge.return_value = SimpleNamespace(name="Блок 1")
    api.get_fridge_members.return_value = []
    api.get_fridge_invite.return_value = SimpleNamespace(code="SECRET")
    session = AsyncMock()
    bot = Bot(token="1:fake", session=session)
    dispatcher["api_client"] = api

    async def run() -> None:
        for chat_type in ["group", "supergroup", "private"]:
            msg = Message(
                date=datetime.now(UTC),
                message_id=1,
                from_user=USER,
                chat=Chat(id=10 if chat_type == "private" else -100, type=chat_type),
                text="/block",
            )
            callback = CallbackQuery(
                id="cb",
                from_user=USER,
                chat_instance="chat",
                data="menu:block",
                message=msg,
            )
            await dispatcher.feed_update(bot, Update(update_id=1, message=msg))
            await dispatcher.feed_update(
                bot, Update(update_id=2, callback_query=callback)
            )
            if chat_type != "private":
                session.assert_not_awaited()
                api.authenticate_user.assert_not_awaited()
        replies = [
            call.args[1]
            for call in session.await_args_list
            if hasattr(call.args[1], "text") and call.args[1].text
        ]
        assert len(replies) == 2
        assert all("SECRET" in reply.text and "412" in reply.text for reply in replies)

    asyncio.run(run())


@pytest.mark.parametrize("action", ["confirm", "cancel"])
@pytest.mark.parametrize("legacy", [True, False])
def test_old_draft_buttons_preserve_photo_draft(action: str, legacy: bool) -> None:
    state = FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=10, user_id=10))
    api = AsyncMock(spec=BackendClient)
    api.authenticate_user.return_value = SimpleNamespace(access_token="jwt")
    api.recognize_text.return_value = SimpleNamespace(
        items=[ProductDraft(name="Молоко", quantity=Decimal(500), unit="ml")],
        warnings=[],
    )
    api.recognize_photo.return_value = SimpleNamespace(
        items=[ImageProductDraft(name="Яйца", quantity=Decimal(6), unit="pcs")],
        warnings=[],
    )
    api.create_products_batch.return_value = []
    text = AsyncMock(text="Молоко 500 мл", from_user=USER)
    photo = AsyncMock(photo=[object()], caption="фото", from_user=USER)

    def button(message: AsyncMock, index: int) -> str:
        edit = message.answer.return_value.edit_text.await_args
        data = edit.kwargs["reply_markup"].inline_keyboard[0][index].callback_data
        assert isinstance(data, str)
        return data

    async def run() -> None:
        await handle_text_recognition(text, state, api)
        await handle_photo_recognition(photo, AsyncMock(), state, api)
        current = await state.get_data()
        old_data = (
            f"draft:{action}" if legacy else button(text, int(action == "cancel"))
        )
        old = AsyncMock(data=old_data, from_user=USER)
        if action == "confirm":
            await handle_draft_confirm(old, state, api)
        else:
            await handle_draft_cancel(old, state)
        api.create_products_batch.assert_not_awaited()
        assert await state.get_data() == current
        new = AsyncMock(data=button(photo, int(action == "cancel")), from_user=USER)
        if action == "confirm":
            await handle_draft_confirm(new, state, api)
            saved = api.create_products_batch.await_args
            assert saved is not None and [i.name for i in saved.args[1]] == ["Яйца"]
        else:
            await handle_draft_cancel(new, state)
            api.create_products_batch.assert_not_awaited()
        assert await state.get_data() == {}

    asyncio.run(run())


def test_concurrent_draft_confirmations_save_once(dispatcher: Dispatcher) -> None:
    bot = Bot(token="1:fake", session=AsyncMock())
    api = dispatcher["api_client"]
    api.authenticate_user.return_value = SimpleNamespace(access_token="jwt")
    msg = Message(
        date=datetime.now(UTC), message_id=1, chat=Chat(id=10, type="private")
    )

    async def run() -> None:
        state = dispatcher.fsm.get_context(bot=bot, chat_id=10, user_id=10)
        await state.set_data(
            {
                "draft_id": "abc",
                "draft_items": [{"name": "Яйца", "quantity": "6", "unit": "pcs"}],
            }
        )

        async def submit(index: int) -> None:
            callback = CallbackQuery(
                id=str(index),
                from_user=USER,
                chat_instance="chat",
                data="draft:confirm:abc",
                message=msg,
            )
            await dispatcher.feed_update(
                bot, Update(update_id=index, callback_query=callback)
            )

        async def save(token: str, items: list[object]) -> list[object]:
            await asyncio.sleep(0.01)
            return items

        api.create_products_batch.side_effect = save
        await asyncio.gather(submit(1), submit(2))
        api.create_products_batch.assert_awaited_once()

    asyncio.run(run())
