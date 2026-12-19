import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException

from backend.modules.barcodes.service import (
    lookup_barcode,
    valid_checksum,
)


def test_barcode_checksum() -> None:
    """Проверяет корректные и ошибочные штрихкоды"""

    assert valid_checksum("3017620422003")
    assert valid_checksum("5449000000996")
    assert valid_checksum("036000291452")

    assert not valid_checksum("3017620422004")
    assert not valid_checksum("123")
    assert not valid_checksum("abcdefgh")


def test_barcode_found() -> None:
    """Проверяет получение карточки из внешнего API"""

    response = httpx.Response(
        status_code=200,
        request=httpx.Request(
            "GET",
            "https://world.openfoodfacts.org",
        ),
        json={
            "status": 1,
            "product": {
                "product_name_ru": "Молоко",
                "product_quantity": 930,
                "product_quantity_unit": "ml",
            },
        },
    )

    fake = AsyncMock(return_value=response)

    with patch("httpx.AsyncClient.get", fake):
        result = asyncio.run(lookup_barcode("3017620422003"))

    assert result.name == "Молоко"
    assert result.quantity == 930
    assert result.unit == "ml"
    assert result.expires_on is None
    assert result.warnings == []


def test_barcode_not_found() -> None:
    """Проверяет отсутствие товара в базе данных"""

    fake = AsyncMock(return_value=httpx.Response(status_code=404))

    with patch("httpx.AsyncClient.get", fake):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(lookup_barcode("3017620422003"))

    assert exc.value.status_code == 404
