import asyncio
from io import BytesIO
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from PIL import Image

from backend.modules.ai.images import prepare_image
from backend.modules.ai.service import recognize_image


def test_prepare_image() -> None:
    """Проверяет преобразование PNG в JPEG"""

    buffer = BytesIO()

    Image.new(
        "RGB",
        (3000, 1500),
        color="white",
    ).save(buffer, format="PNG")

    result = prepare_image(buffer.getvalue())

    with Image.open(BytesIO(result)) as image:
        assert image.format == "JPEG"
        assert image.size == (2400, 1200)


def test_invalid_image() -> None:
    """Отклоняет произвольные данные вместо изображения"""

    with pytest.raises(HTTPException) as exc:
        prepare_image(b"not an image")

    assert exc.value.status_code == 415


def test_receipt_removes_expiry() -> None:
    """Запрещает использование даты чека как срока годности"""

    fake = AsyncMock(
        return_value=(
            '{"items":[{"name":"Молоко",'
            '"quantity":"1000","unit":"ml",'
            '"expires_on":"2027-01-01","price":"89.90"}]}'
        )
    )

    with patch(
        "backend.modules.ai.service.generate_from_image",
        fake,
    ):
        result = asyncio.run(recognize_image(b"test", "receipt"))

    assert result.items[0].expires_on is None
    assert result.items[0].price is not None


def test_unknown_quantity_warning() -> None:
    """Проверяет предупреждение при неизвестном количестве"""

    fake = AsyncMock(
        return_value=('{"items":[{"name":"Макароны","quantity":"1","unit":"pack"}]}')
    )

    with patch(
        "backend.modules.ai.service.generate_from_image",
        fake,
    ):
        result = asyncio.run(recognize_image(b"test", "photo"))

    assert result.items[0].quantity is None
    assert result.items[0].unit is None
    assert len(result.warnings) == 1


def test_unknown_unit_preserves_receipt_items() -> None:
    """Не теряет остальные позиции чека при неизвестной единице"""

    fake = AsyncMock(
        return_value=(
            '{"items":['
            '{"name":"Молоко","quantity":"1","unit":"л"},'
            '{"name":"Сыр","quantity":"200","unit":"g"}'
            "]}"
        )
    )

    with patch(
        "backend.modules.ai.service.generate_from_image",
        fake,
    ):
        result = asyncio.run(recognize_image(b"test", "receipt"))

    assert len(result.items) == 2
    assert result.items[0].quantity is None
    assert result.items[0].unit is None
    assert result.items[1].quantity == 200
    assert result.items[1].unit == "g"
    assert len(result.warnings) == 1
