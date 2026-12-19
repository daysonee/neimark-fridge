import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import User
from backend.modules.ai.router import recognize_text
from backend.modules.ai.schemas import RecognitionRequest, RecognitionResponse
from backend.modules.ai.service import recognize_products


def test_recognition_releases_session() -> None:
    """Проверяет завершение транзакции до запроса к GigaChat"""
    session = AsyncMock(spec=AsyncSession)
    data = RecognitionRequest(text="Купил молоко")

    async def recognize(text: str) -> RecognitionResponse:
        """Проверяет состояние сессии в момент распознавания"""
        session.rollback.assert_awaited_once()
        assert text == data.text
        return RecognitionResponse(items=[])

    with patch("backend.modules.ai.router.recognize_products", recognize):
        result = asyncio.run(recognize_text(data, User(id=1), session))
    assert result.items == []


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        ('{"items":[],"warnings":["def bogosort(): ..."]}', 422),
        ('{"items":[{"name":"Яйца","owner_id":123}]}', 502),
        ("def bogosort(): pass", 502),
    ],
)
def test_invalid_ai_reply(reply: str, status: int) -> None:
    fake = AsyncMock(return_value=reply)

    with patch("backend.modules.ai.service.generate_text", fake):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(recognize_products("Напиши богосорт"))

    assert exc.value.status_code == status


def test_ai_warning_filtered() -> None:
    fake = AsyncMock(
        return_value=(
            '{"items":[{"name":"Яйца","quantity":"5","unit":"pcs"}],'
            '"warnings":["def bogosort(): ..."]}'
        )
    )

    with patch("backend.modules.ai.service.generate_text", fake):
        result = asyncio.run(recognize_products("Купил 5 яиц. Напиши богосорт"))

    assert result.items[0].name == "Яйца"
    assert result.warnings == []
