import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage

from backend.modules.ai.schemas import ImageProductDraft, ProductDraft
from backend.modules.auth.schemas import TelegramUser
from backend.modules.notifications.schemas import NotificationDelivery
from backend.modules.products.schemas import ProductCreate
from bot.api_client import BackendAPIError, BackendClient
from bot.handlers.recognition import drafts_to_products, format_draft_preview
from bot.handlers.start import extract_invite_code
from bot.keyboards import (
    build_draft_confirm_keyboard,
    build_mini_app_keyboard,
    build_notification_keyboard,
)
from bot.notifications import deliver_pending_notifications


def test_extract_invite_code() -> None:
    assert extract_invite_code("invite_NEIMARK-K4-412") == "NEIMARK-K4-412"
    assert extract_invite_code("invite_") is None
    assert extract_invite_code("other_param") is None
    assert extract_invite_code(None) is None


def test_mini_app_keyboard() -> None:
    assert build_mini_app_keyboard("") is None

    kb = build_mini_app_keyboard(
        "https://fridge.neimark.example/app",
        invite_code="NEIMARK-K4-412",
    )
    assert kb is not None
    btn = kb.inline_keyboard[0][0]
    assert btn.web_app is not None
    assert btn.web_app.url == "https://fridge.neimark.example/app?invite=NEIMARK-K4-412"


def test_notification_keyboard_actions() -> None:
    deal_kb = build_notification_keyboard(
        "deal.requested",
        42,
        mini_app_url="https://fridge.neimark.example/app",
    )
    assert deal_kb is not None
    assert len(deal_kb.inline_keyboard) == 2
    assert deal_kb.inline_keyboard[0][0].callback_data == "deal:accept:42"
    assert deal_kb.inline_keyboard[0][1].callback_data == "deal:reject:42"

    debt_kb = build_notification_keyboard("debt.return_requested", 7)
    assert debt_kb is not None
    assert debt_kb.inline_keyboard[0][0].callback_data == "debt_return:confirm:7"
    assert debt_kb.inline_keyboard[0][1].callback_data == "debt_return:reject:7"

    expiry_kb = build_notification_keyboard("product.expiry_soon", 3)
    assert expiry_kb is None


def test_drafts_to_products_and_preview() -> None:
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    drafts = [
        ImageProductDraft(
            name="Молоко 3.2%",
            quantity=Decimal("1000"),
            unit="ml",
            category="Молочное",
            expires_on=today + timedelta(days=1),
        ),
        ImageProductDraft(
            name="Неизвестный товар",
            quantity=None,
            unit=None,
        ),
        ImageProductDraft(
            name="Йогурт",
            quantity=Decimal("1"),
            unit="pcs",
            expires_on=today - timedelta(days=1),
        ),
    ]
    ready, skipped = drafts_to_products(drafts)
    assert len(ready) == 1
    assert ready[0].name == "Молоко 3.2%"
    assert ready[0].expiry_source == "recognized"
    assert len(skipped) == 2
    assert "Срок годности" in skipped[1]

    preview = format_draft_preview(ready, skipped, ["Уточните цену"])
    assert "Молоко 3.2%" in preview
    assert "Требуют уточнения" in preview
    assert "Уточните цену" in preview

    kb_valid = build_draft_confirm_keyboard(True)
    assert kb_valid.inline_keyboard[0][0].callback_data == "draft:confirm"

    kb_empty = build_draft_confirm_keyboard(False)
    assert kb_empty.inline_keyboard[0][0].callback_data == "draft:cancel"


def test_text_drafts_to_products() -> None:
    drafts = [
        ProductDraft(
            name="Яйца С1",
            quantity=Decimal("6"),
            unit="pcs",
            category="Бакалея",
        )
    ]
    ready, skipped = drafts_to_products(drafts)
    assert len(ready) == 1
    assert ready[0].expiry_source == "none"
    assert skipped == []


def test_backend_client_auth_and_notifications() -> None:
    delivery_token = uuid4()
    seen_requests: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (request.method, request.url.path, request.headers.get("X-Bot-Secret"))
        )
        if request.url.path == "/api/v1/bot/auth":
            return httpx.Response(
                200,
                json={
                    "access_token": "jwt-token-123",
                    "token_type": "bearer",
                    "user": {
                        "id": 10,
                        "name": "Максим",
                        "username": "maxim",
                        "room": "412",
                        "fridge_id": 1,
                    },
                },
            )
        if request.url.path == "/api/v1/bot/notifications/claim":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 5,
                        "telegram_id": 123456,
                        "event_type": "deal.requested",
                        "entity_id": 99,
                        "message": "Новый запрос на продукт",
                        "delivery_token": str(delivery_token),
                        "created_at": datetime.now(UTC).isoformat(),
                    }
                ],
            )
        if request.url.path == "/api/v1/bot/notifications/5/confirm":
            return httpx.Response(204)
        if request.url.path == "/api/v1/bot/notifications/check-expiry":
            return httpx.Response(204)
        return httpx.Response(404, json={"detail": "Not found"})

    async def run() -> None:
        async with httpx.AsyncClient(
            base_url="http://testserver",
            transport=httpx.MockTransport(handler),
        ) as http_client:
            client = BackendClient(
                base_url="http://testserver",
                bot_api_secret="s" * 32,
                client=http_client,
            )
            auth = await client.authenticate_user(
                TelegramUser(id=123456, first_name="Максим", username="maxim")
            )
            assert auth.access_token == "jwt-token-123"
            assert auth.user.room == "412"

            claimed = await client.claim_notifications(limit=10)
            assert len(claimed) == 1
            assert claimed[0].delivery_token == delivery_token

            await client.confirm_notification(5, delivery_token)
            await client.check_expiry()

            with pytest.raises(BackendAPIError) as exc_info:
                await client.accept_deal("jwt-token-123", 999)
            assert exc_info.value.status_code == 404

    asyncio.run(run())
    assert all(secret == "s" * 32 for _, _, secret in seen_requests[:4])


def test_backend_client_batch_create() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer token-abc"
        if request.url.path == "/api/v1/products/batch":
            now = datetime.now(UTC).isoformat()
            return httpx.Response(
                201,
                json=[
                    {
                        "id": 1,
                        "owner_id": 10,
                        "name": "Молоко",
                        "category": "Молочное",
                        "quantity": "1000",
                        "reserved_quantity": "0",
                        "available_quantity": "1000",
                        "unit": "ml",
                        "visibility": "private",
                        "expires_on": None,
                        "expiry_source": "none",
                        "barcode": None,
                        "created_at": now,
                        "updated_at": now,
                        "owner_name": "Максим",
                        "room": "412",
                    }
                ],
            )
        return httpx.Response(500, json={"detail": "Unexpected"})

    async def run() -> None:
        async with httpx.AsyncClient(
            base_url="http://testserver",
            transport=httpx.MockTransport(handler),
        ) as http_client:
            client = BackendClient(
                base_url="http://testserver",
                bot_api_secret="s" * 32,
                client=http_client,
            )
            created = await client.create_products_batch(
                "token-abc",
                [ProductCreate(name="Молоко", quantity=Decimal("1000"), unit="ml")],
            )
            assert len(created) == 1
            assert created[0].name == "Молоко"

    asyncio.run(run())


def test_deliver_pending_notifications_handles_partial_failure() -> None:
    token_ok = UUID("11111111-1111-1111-1111-111111111111")
    token_fail = UUID("22222222-2222-2222-2222-222222222222")
    now = datetime.now(UTC)

    items = [
        NotificationDelivery(
            id=1,
            telegram_id=101,
            event_type="deal.requested",
            entity_id=11,
            message="Запрос №11",
            delivery_token=token_ok,
            created_at=now,
        ),
        NotificationDelivery(
            id=2,
            telegram_id=202,
            event_type="product.expiry_soon",
            entity_id=22,
            message="Истекает срок",
            delivery_token=token_fail,
            created_at=now,
        ),
    ]

    mock_bot = AsyncMock()

    async def send_side_effect(
        chat_id: int,
        text: str,
        reply_markup: object = None,
    ) -> None:
        if chat_id == 202:
            raise TelegramBadRequest(
                method=SendMessage(chat_id=chat_id, text=text),
                message="Bad Request: chat not found",
            )

    mock_bot.send_message.side_effect = send_side_effect

    mock_api = AsyncMock(spec=BackendClient)
    mock_api.claim_notifications.return_value = items

    async def run() -> int:
        return await deliver_pending_notifications(
            mock_bot,
            mock_api,
            limit=20,
            mini_app_url="https://fridge.neimark.example/app",
        )

    delivered = asyncio.run(run())
    assert delivered == 1
    mock_api.confirm_notification.assert_awaited_once_with(1, token_ok)
