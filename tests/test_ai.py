import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from backend.modules.ai.service import recognize_products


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
