from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

import httpx

from backend.modules.ai.schemas import ImageRecognitionResponse, RecognitionResponse
from backend.modules.auth.schemas import AuthResponse, TelegramUser
from backend.modules.deals.schemas import DealRead
from backend.modules.debts.schemas import DebtDetailRead, DebtRead
from backend.modules.fridges.schemas import (
    FridgeInvite,
    FridgeRead,
    LeavePreview,
    LeaveResponse,
)
from backend.modules.notifications.schemas import NotificationDelivery
from backend.modules.products.schemas import (
    ProductConsume,
    ProductCreate,
    ProductRead,
)
from backend.modules.recipes.schemas import RecipeRequest, RecipeResponse
from backend.modules.shopping.schemas import ShoppingItemRead, ShoppingTransferItem
from backend.modules.users.schemas import MemberRead, UserRead


class BackendAPIError(Exception):
    """Ошибка взаимодействия бота с HTTP API бэкенда."""

    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Backend API error ({status_code}): {detail}")


class BackendClient:
    """Асинхронный HTTPX-клиент для обращения бота к FastAPI бэкенду."""

    def __init__(
        self,
        base_url: str,
        bot_api_secret: str,
        timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._bot_api_secret = bot_api_secret
        self._owns_client = client is None
        self._timeout = timeout
        self._client = client or httpx.AsyncClient(
            base_url=self._base_url,
            timeout=timeout,
            trust_env=False,
        )

    async def close(self) -> None:
        """Закрывает внутренний HTTP-клиент."""
        if self._owns_client:
            await self._client.aclose()

    def _bot_headers(self) -> dict[str, str]:
        return {"X-Bot-Secret": self._bot_api_secret}

    @staticmethod
    def _auth_headers(access_token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token}"}

    @staticmethod
    def _extract_error(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text or "Неизвестная ошибка сервера"
        if isinstance(payload, dict) and "detail" in payload:
            detail = payload["detail"]
            if isinstance(detail, str):
                return detail
            return str(detail)
        return response.text or "Неизвестная ошибка сервера"

    async def _request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json: object = None,
        params: dict[str, Any] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method,
                path,
                headers=headers,
                json=json,
                params=params,
                files=files,
                timeout=timeout if timeout is not None else self._client.timeout,
            )
        except httpx.HTTPError as exc:
            raise BackendAPIError(503, f"Сервер недоступен: {exc}") from exc

        if response.status_code >= 400:
            raise BackendAPIError(response.status_code, self._extract_error(response))
        return response

    async def authenticate_user(self, user: TelegramUser) -> AuthResponse:
        """Регистрирует или авторизует пользователя через bot API."""
        response = await self._request(
            "POST",
            "/api/v1/bot/auth",
            headers=self._bot_headers(),
            json=user.model_dump(mode="json"),
        )
        return AuthResponse.model_validate(response.json())

    async def claim_notifications(
        self, limit: int = 20
    ) -> list[NotificationDelivery]:
        """Забирает пачку уведомлений для доставки пользователям."""
        response = await self._request(
            "POST",
            "/api/v1/bot/notifications/claim",
            headers=self._bot_headers(),
            params={"limit": limit},
        )
        items = response.json()
        return [NotificationDelivery.model_validate(item) for item in items]

    async def confirm_notification(
        self, notification_id: int, delivery_token: UUID
    ) -> None:
        """Подтверждает доставку уведомления пользователю."""
        await self._request(
            "POST",
            f"/api/v1/bot/notifications/{notification_id}/confirm",
            headers=self._bot_headers(),
            json={"delivery_token": str(delivery_token)},
        )

    async def check_expiry(self) -> None:
        """Запускает проверку истекающих сроков годности."""
        await self._request(
            "POST",
            "/api/v1/bot/notifications/check-expiry",
            headers=self._bot_headers(),
        )

    async def recognize_text(
        self, access_token: str, text: str
    ) -> RecognitionResponse:
        """Распознаёт список продуктов из текста."""
        response = await self._request(
            "POST",
            "/api/v1/recognition/text",
            headers=self._auth_headers(access_token),
            json={"text": text},
        )
        return RecognitionResponse.model_validate(response.json())

    async def recognize_receipt(
        self,
        access_token: str,
        image_bytes: bytes,
        filename: str = "receipt.jpg",
        content_type: str = "image/jpeg",
    ) -> ImageRecognitionResponse:
        """Распознаёт продукты с фотографии кассового чека."""
        response = await self._request(
            "POST",
            "/api/v1/recognition/receipt",
            headers=self._auth_headers(access_token),
            files={"file": (filename, image_bytes, content_type)},
        )
        return ImageRecognitionResponse.model_validate(response.json())

    async def recognize_photo(
        self,
        access_token: str,
        image_bytes: bytes,
        filename: str = "photo.jpg",
        content_type: str = "image/jpeg",
    ) -> ImageRecognitionResponse:
        """Распознаёт продукты с фотографии."""
        response = await self._request(
            "POST",
            "/api/v1/recognition/photo",
            headers=self._auth_headers(access_token),
            files={"file": (filename, image_bytes, content_type)},
        )
        return ImageRecognitionResponse.model_validate(response.json())

    async def create_products_batch(
        self,
        access_token: str,
        items: list[ProductCreate],
    ) -> list[ProductRead]:
        """Сохраняет подтверждённые черновики продуктов одной транзакцией."""
        response = await self._request(
            "POST",
            "/api/v1/products/batch",
            headers=self._auth_headers(access_token),
            json={
                "items": [
                    item.model_dump(mode="json", exclude_unset=True) for item in items
                ]
            },
        )
        return [ProductRead.model_validate(item) for item in response.json()]

    async def accept_deal(self, access_token: str, deal_id: int) -> DealRead:
        """Принимает входящую сделку."""
        response = await self._request(
            "POST",
            f"/api/v1/deals/{deal_id}/accept",
            headers=self._auth_headers(access_token),
        )
        return DealRead.model_validate(response.json())

    async def reject_deal(self, access_token: str, deal_id: int) -> DealRead:
        """Отклоняет входящую сделку."""
        response = await self._request(
            "POST",
            f"/api/v1/deals/{deal_id}/reject",
            headers=self._auth_headers(access_token),
        )
        return DealRead.model_validate(response.json())

    async def get_debt(self, access_token: str, debt_id: int) -> DebtDetailRead:
        """Получает детали задолженности вместе с заявками на возврат."""
        response = await self._request(
            "GET",
            f"/api/v1/debts/{debt_id}",
            headers=self._auth_headers(access_token),
        )
        return DebtDetailRead.model_validate(response.json())

    async def confirm_debt_return(
        self, access_token: str, debt_id: int, request_id: int
    ) -> DebtDetailRead:
        """Подтверждает заявку на возврат долга."""
        response = await self._request(
            "POST",
            f"/api/v1/debts/{debt_id}/return-requests/{request_id}/confirm",
            headers=self._auth_headers(access_token),
        )
        return DebtDetailRead.model_validate(response.json())

    async def reject_debt_return(
        self, access_token: str, debt_id: int, request_id: int
    ) -> DebtDetailRead:
        """Отклоняет заявку на возврат долга."""
        response = await self._request(
            "POST",
            f"/api/v1/debts/{debt_id}/return-requests/{request_id}/reject",
            headers=self._auth_headers(access_token),
        )
        return DebtDetailRead.model_validate(response.json())

    async def get_products(
        self,
        access_token: str,
        scope: Literal["mine", "block"] = "mine",
        limit: int = 30,
    ) -> list[ProductRead]:
        """Возвращает продукты пользователя или общие продукты блока."""
        response = await self._request(
            "GET",
            "/api/v1/products",
            headers=self._auth_headers(access_token),
            params={"scope": scope, "limit": limit},
        )
        return [ProductRead.model_validate(item) for item in response.json()]

    async def consume_product(
        self,
        access_token: str,
        product_id: int,
        data: ProductConsume,
        operation_id: UUID,
    ) -> ProductRead:
        """Списывает продукт полностью или частично из диалога бота."""
        headers = {
            **self._auth_headers(access_token),
            "Idempotency-Key": str(operation_id),
        }
        response = await self._request(
            "POST",
            f"/api/v1/products/{product_id}/consume",
            headers=headers,
            json=data.model_dump(mode="json", exclude_none=True),
        )
        return ProductRead.model_validate(response.json())

    async def get_current_fridge(self, access_token: str) -> FridgeRead | None:
        """Возвращает текущий общий блок пользователя, если он подключён."""
        response = await self._request(
            "GET",
            "/api/v1/fridges/current",
            headers=self._auth_headers(access_token),
        )
        payload = response.json()
        return FridgeRead.model_validate(payload) if payload is not None else None

    async def get_fridge_members(self, access_token: str) -> list[MemberRead]:
        """Возвращает список участников текущего блока."""
        response = await self._request(
            "GET",
            "/api/v1/fridges/current/members",
            headers=self._auth_headers(access_token),
        )
        return [MemberRead.model_validate(item) for item in response.json()]

    async def get_fridge_invite(self, access_token: str) -> FridgeInvite:
        """Возвращает инвайт-код текущего блока."""
        response = await self._request(
            "GET",
            "/api/v1/fridges/current/invite",
            headers=self._auth_headers(access_token),
        )
        return FridgeInvite.model_validate(response.json())

    async def create_fridge(
        self,
        access_token: str,
        name: str,
        room: str,
    ) -> FridgeRead:
        """Создаёт новый общий холодильник блока и подключает пользователя."""
        response = await self._request(
            "POST",
            "/api/v1/fridges",
            headers=self._auth_headers(access_token),
            json={"name": name, "room": room},
        )
        return FridgeRead.model_validate(response.json())

    async def join_fridge(
        self,
        access_token: str,
        code: str,
        room: str,
    ) -> FridgeRead:
        """Присоединяет пользователя к блоку по инвайт-коду."""
        response = await self._request(
            "POST",
            "/api/v1/fridges/join",
            headers=self._auth_headers(access_token),
            json={"code": code, "room": room},
        )
        return FridgeRead.model_validate(response.json())

    async def update_room(
        self,
        access_token: str,
        room: str,
    ) -> UserRead:
        """Обновляет номер комнаты пользователя в текущем блоке."""
        response = await self._request(
            "PATCH",
            "/api/v1/fridges/current/membership",
            headers=self._auth_headers(access_token),
            json={"room": room},
        )
        return UserRead.model_validate(response.json())

    async def get_leave_preview(self, access_token: str) -> LeavePreview:
        """Возвращает предпросмотр последствий выхода из блока."""
        response = await self._request(
            "GET",
            "/api/v1/fridges/current/leave-preview",
            headers=self._auth_headers(access_token),
        )
        return LeavePreview.model_validate(response.json())

    async def leave_fridge(
        self,
        access_token: str,
        preview: LeavePreview,
    ) -> LeaveResponse:
        """Выполняет подтверждённый выход пользователя из общего блока."""
        response = await self._request(
            "POST",
            "/api/v1/fridges/current/leave",
            headers=self._auth_headers(access_token),
            json={
                "confirm": True,
                "preview": preview.model_dump(mode="json"),
            },
        )
        return LeaveResponse.model_validate(response.json())

    async def get_shopping_items(
        self,
        access_token: str,
        purchased: bool | None = None,
    ) -> list[ShoppingItemRead]:
        """Возвращает список покупок пользователя."""
        params: dict[str, Any] = {"limit": 50}
        if purchased is not None:
            params["purchased"] = purchased
        response = await self._request(
            "GET",
            "/api/v1/shopping/items",
            headers=self._auth_headers(access_token),
            params=params,
        )
        return [ShoppingItemRead.model_validate(item) for item in response.json()]

    async def toggle_shopping_item(
        self,
        access_token: str,
        item_id: int,
        purchased: bool,
    ) -> ShoppingItemRead:
        """Переключает отметку покупки позиции в списке."""
        response = await self._request(
            "PATCH",
            f"/api/v1/shopping/items/{item_id}",
            headers=self._auth_headers(access_token),
            json={"purchased": purchased},
        )
        return ShoppingItemRead.model_validate(response.json())

    async def transfer_shopping_items(
        self,
        access_token: str,
        items: list[ShoppingTransferItem],
    ) -> list[ProductRead]:
        """Переносит отмеченные покупки в холодильник."""
        response = await self._request(
            "POST",
            "/api/v1/shopping/transfer",
            headers=self._auth_headers(access_token),
            json={
                "items": [
                    it.model_dump(mode="json", exclude_none=True) for it in items
                ]
            },
        )
        return [ProductRead.model_validate(item) for item in response.json()]

    async def get_deals(
        self, access_token: str, limit: int = 20
    ) -> list[DealRead]:
        """Возвращает сделки пользователя."""
        response = await self._request(
            "GET",
            "/api/v1/deals",
            headers=self._auth_headers(access_token),
            params={"limit": limit},
        )
        return [DealRead.model_validate(item) for item in response.json()]

    async def confirm_deal(self, access_token: str, deal_id: int) -> DealRead:
        """Подтверждает передачу продукта по сделке."""
        response = await self._request(
            "POST",
            f"/api/v1/deals/{deal_id}/confirm",
            headers=self._auth_headers(access_token),
        )
        return DealRead.model_validate(response.json())

    async def get_debts(
        self, access_token: str, limit: int = 20
    ) -> list[DebtRead]:
        """Возвращает задолженности пользователя."""
        response = await self._request(
            "GET",
            "/api/v1/debts",
            headers=self._auth_headers(access_token),
            params={"limit": limit},
        )
        return [DebtRead.model_validate(item) for item in response.json()]

    async def request_debt_return(
        self,
        access_token: str,
        debt_id: int,
        quantity: Decimal,
        operation_id: UUID,
    ) -> DebtDetailRead:
        """Отправляет кредитору заявку на возврат долга."""
        headers = {
            **self._auth_headers(access_token),
            "Idempotency-Key": str(operation_id),
        }
        response = await self._request(
            "POST",
            f"/api/v1/debts/{debt_id}/return-requests",
            headers=headers,
            json={"quantity": str(quantity)},
        )
        return DebtDetailRead.model_validate(response.json())

    async def generate_recipe(
        self,
        access_token: str,
        data: RecipeRequest,
    ) -> RecipeResponse:
        """Генерирует рецепт по продуктам холодильника через GigaChat."""
        response = await self._request(
            "POST",
            "/api/v1/recipes/generate",
            # До двух попыток, каждая включает генерацию и проверку.
            timeout=self._timeout * 4 + 5,
            headers=self._auth_headers(access_token),
            json=data.model_dump(mode="json"),
        )
        return RecipeResponse.model_validate(response.json())
