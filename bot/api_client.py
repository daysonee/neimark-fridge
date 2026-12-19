from typing import Any
from uuid import UUID

import httpx

from backend.modules.ai.schemas import ImageRecognitionResponse, RecognitionResponse
from backend.modules.auth.schemas import AuthResponse, TelegramUser
from backend.modules.deals.schemas import DealRead
from backend.modules.debts.schemas import DebtDetailRead
from backend.modules.notifications.schemas import NotificationDelivery
from backend.modules.products.schemas import ProductCreate, ProductRead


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
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method,
                path,
                headers=headers,
                json=json,
                params=params,
                files=files,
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
