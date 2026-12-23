import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Product
from backend.modules.recipes.schemas import RecipeCreate, RecipeRequest
from backend.modules.recipes.service import generate_recipe
from backend.modules.recipes.storage import save_recipe
from backend.modules.users.schemas import SettingsRead, SettingsUpdate
from backend.modules.users.service import get_settings


def test_default_settings() -> None:
    """Проверяет получение настроек по умолчанию без записи в базу"""
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    settings = asyncio.run(get_settings(session, 1))

    assert settings.default_visibility == "private"
    assert settings.default_expiry_days is None
    session.commit.assert_not_awaited()


def test_partial_settings_update() -> None:
    """Проверяет частичное обновление и валидацию настроек"""
    data = SettingsUpdate(default_expiry_days=None, notify_expiry=False)
    assert data.model_dump(exclude_unset=True) == {
        "default_expiry_days": None,
        "notify_expiry": False,
    }
    for invalid in ({}, {"user_id": 2}, {"servings": 7}, {"notify_deals": "false"}):
        with pytest.raises(ValidationError):
            SettingsUpdate.model_validate(invalid)


def test_recipe_settings() -> None:
    """Проверяет применение настроек рецепта и правила сохранения"""
    session = AsyncMock(spec=AsyncSession)
    settings = SettingsRead(
        servings=3,
        max_cooking_minutes=20,
        allow_neighbor_products=True,
        allow_extra_purchases=True,
    )
    product = Product(
        id=1,
        owner_id=2,
        name="Яйца",
        quantity=Decimal(3),
        reserved_quantity=Decimal(0),
        unit="pcs",
        visibility="public",
    )
    response = """
    {"recipe": {
        "title": "Яйца",
        "cooking_minutes": 10,
        "ingredients": [{"product_id": 1, "quantity": "2"}],
        "purchases": [{"name": "Соль", "quantity": "1", "unit": "g"}],
        "steps": ["Сварить яйца"]
    }}
    """
    module = "backend.modules.recipes.service"
    with (
        patch(f"{module}.get_settings", return_value=settings),
        patch(f"{module}.get_available_products", return_value=[product]) as products,
        patch(f"{module}.generate_text", return_value=response),
        patch(f"{module}.review_recipe", return_value=None),
    ):
        result = asyncio.run(generate_recipe(session, 1, RecipeRequest()))
        assert products.call_args.kwargs["allow_neighbor_products"]
        assert result.servings == 3
        assert [item.status for item in result.ingredients] == [
            "neighbor_request",
            "purchase",
        ]

        request = RecipeRequest(allow_extra_purchases=False)
        with pytest.raises(HTTPException) as error:
            asyncio.run(generate_recipe(session, 1, request))
        assert error.value.status_code == 502

    # Если сосед скрыл свою партию после генерации, сохранять её нельзя.
    session.scalars.return_value = Mock(all=Mock(return_value=[]))
    data = RecipeCreate.model_validate(result.model_dump())
    with pytest.raises(HTTPException) as error:
        asyncio.run(save_recipe(session, 1, data))
    assert error.value.status_code == 409
    session.commit.assert_not_awaited()
