import asyncio
import json
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from backend.core.database import Base
from backend.models import Product, User
from backend.modules.recipes import service
from backend.modules.recipes.schemas import RecipeDraft, RecipeRequest
from frontend.router import UNIT_LABELS, templates


def product(pid: int, owner: int) -> Product:
    return Product(
        id=pid,
        owner_id=owner,
        name="Яйца" if owner == 1 else "Помидоры",
        quantity=Decimal(3),
        reserved_quantity=Decimal(0),
        unit="pcs",
        visibility="public",
    )


def test_recipe_sources_share_prompt_limit() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.tables["users"].create(engine)
    Base.metadata.tables["products"].create(engine)
    with Session(engine) as db:
        for uid, fridge in [(1, 1), (2, 1), (3, 2)]:
            db.add(User(id=uid, telegram_id=uid, fridge_id=fridge, name=str(uid)))
        db.add_all(product(pid, 1) for pid in range(1, 31))
        private = product(31, 2)
        private.visibility = "private"
        db.add_all([private, product(32, 3), product(33, 2)])
        db.commit()
        session = AsyncMock(spec=AsyncSession)
        session.scalars.side_effect = db.scalars
        own = asyncio.run(service.get_available_products(session, 1))
        assert [p.id for p in own] == list(range(1, 31))
        mixed = asyncio.run(
            service.get_available_products(session, 1, allow_neighbor_products=True)
        )
        assert {p.id for p in mixed} == {*range(1, 30), 33}


def draft(neighbor: bool, purchases: bool, own: bool = True) -> RecipeDraft:
    ids = ([1] if own else []) + ([2] if neighbor else [])
    return RecipeDraft.model_validate(
        {
            "title": "Омлет",
            "cooking_minutes": 10,
            "ingredients": [{"product_id": pid, "quantity": 1} for pid in ids],
            "purchases": [{"name": "Сыр", "quantity": 50, "unit": "g"}]
            if purchases
            else [],
            "steps": ["Приготовить"],
        }
    )


@pytest.mark.parametrize(("neighbor", "purchases"), [(True, False), (False, True)])
def test_recipe_sources_disabled(neighbor: bool, purchases: bool) -> None:
    with pytest.raises(HTTPException) as error:
        service.validate_recipe(
            draft(neighbor, purchases),
            [product(1, 1), product(2, 2)],
            RecipeRequest(),
            1,
        )
    assert error.value.status_code == 502


@pytest.mark.parametrize(
    ("neighbor", "purchases"), [(True, True), (False, True), (True, False)]
)
def test_recipe_sources_generate_and_render(neighbor: bool, purchases: bool) -> None:
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    request = RecipeRequest(
        allow_neighbor_products=neighbor, allow_extra_purchases=purchases
    )
    products = [product(1, 1)] + ([product(2, 2)] if neighbor else [])
    response = json.dumps(
        {"recipe": draft(neighbor, purchases).model_dump(mode="json")}
    )
    with (
        patch.object(service, "review_recipe", return_value=None),
        patch.object(service, "get_available_products", return_value=products),
        patch.object(service, "generate_text", return_value=response) as ai,
    ):
        result = asyncio.run(service.generate_recipe(session, 1, request))
    payload = json.loads(ai.call_args.kwargs["user_text"])
    assert payload["allow_neighbor_products"] is neighbor
    assert payload["allow_extra_purchases"] is purchases
    html = templates.get_template("partials/recipes.html").render(
        generated=result,
        settings=request,
        user=User(fridge_id=1),
        unit_labels=UNIT_LABELS,
    )
    assert ("/deals/create" in html) is neighbor
    assert ("/shopping/add" in html) is purchases
    assert html.count('hx-select=".alert-box"') == int(neighbor) + int(purchases)
    assert "/recipes/save" in html


def test_recipe_sources_empty_fridge() -> None:
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    response = json.dumps(
        {"recipe": draft(False, True, own=False).model_dump(mode="json")}
    )
    with (
        patch.object(service, "review_recipe", return_value=None),
        patch.object(service, "get_available_products", return_value=[]),
        patch.object(service, "generate_text", return_value=response),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(service.generate_recipe(session, 1, RecipeRequest()))
        assert error.value.status_code == 422
        result = asyncio.run(
            service.generate_recipe(
                session, 1, RecipeRequest(allow_extra_purchases=True)
            )
        )
        assert [ing.status for ing in result.ingredients] == ["purchase"]


def test_recipe_sources_reject_empty_recipe() -> None:
    with pytest.raises(HTTPException) as error:
        service.validate_recipe(
            draft(False, False, own=False),
            [],
            RecipeRequest(allow_extra_purchases=True),
            1,
        )
    assert error.value.status_code == 502


def test_real_model_quantity_suffix() -> None:
    milk = product(70, 2)
    milk.unit = "ml"
    milk.quantity = Decimal(250)
    raw = {
        "title": "Яичница с молоком",
        "cooking_minutes": 10,
        "ingredients": [
            {"product_id": 69, "quantity": "3"},
            {"product_id": 70, "quantity": "250 ml"},
        ],
        "purchases": [{"name": "Сыр", "quantity": "30 г", "unit": "g"}],
        "steps": ["Добавьте молоко и сыр"],
    }
    parsed = RecipeDraft.model_validate(raw)
    options = RecipeRequest(allow_neighbor_products=True, allow_extra_purchases=True)
    result = service.validate_recipe(parsed, [product(69, 1), milk], options, 1)
    assert [i.quantity for i in result.ingredients] == [3, 250, 30]
    milk.unit = "g"
    with pytest.raises(HTTPException, match="единицу измерения"):
        service.validate_recipe(parsed, [product(69, 1), milk], options, 1)


def test_source_instructions_match_stock() -> None:
    data = RecipeRequest(allow_neighbor_products=True, allow_extra_purchases=True)
    body = json.loads(
        service.build_recipe_prompt([product(69, 1), product(70, 2)], data, 1)
    )
    assert "70" in body["instructions"] and "purchases" in body["instructions"]
    assert "69" in body["instructions"]


@pytest.mark.parametrize("stock,needed,buy", [(250, 250, 0), (200, 200, 50)])
def test_purchase_only_for_shortfall(stock: int, needed: int, buy: int) -> None:
    milk = product(70, 2)
    milk.name, milk.unit, milk.quantity = "Молоко", "ml", Decimal(stock)
    parsed = RecipeDraft.model_validate(
        {
            "title": "Яичница с молоком",
            "cooking_minutes": 10,
            "ingredients": [{"product_id": 70, "quantity": "100"}],
            "purchases": [{"name": "молоко", "quantity": "150", "unit": "ml"}],
            "steps": ["Добавьте молоко"],
        }
    )
    options = RecipeRequest(allow_neighbor_products=True, allow_extra_purchases=True)
    result = service.validate_recipe(parsed, [milk], options, 1)
    assert result.ingredients[0].quantity == needed
    assert [i.quantity for i in result.ingredients if i.status == "purchase"] == (
        [buy] if buy else []
    )


def test_model_russian_unit_fields() -> None:
    result = RecipeDraft.model_validate(
        {
            "title": "Омлет",
            "cooking_minutes": 15,
            "steps": ["Взбить"],
            "ingredients": [{"product_id": 75, "quantity": "3", "unit": "шт."}],
            "purchases": [{"name": "Молоко", "quantity": "100", "unit": "мл"}],
        }
    )
    assert result.ingredients[0].unit == "pcs"
    assert result.purchases[0].unit == "ml"


@pytest.mark.parametrize("valid_retry", [True, False])
def test_malformed_purchase_retried_once(valid_retry: bool) -> None:
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    recipe = draft(False, True).model_dump(mode="json")
    valid = json.dumps({"recipe": recipe})
    malformed = json.dumps({"recipe": {**recipe, "purchases": ["Соль"]}})
    with (
        patch.object(service, "review_recipe", return_value=None),
        patch.object(service, "get_available_products", return_value=[product(1, 1)]),
        patch.object(
            service,
            "generate_text",
            side_effect=[malformed, valid if valid_retry else malformed],
        ) as ai,
    ):
        task = service.generate_recipe(
            session, 1, RecipeRequest(allow_extra_purchases=True)
        )
        if valid_retry:
            assert asyncio.run(task).ingredients[-1].status == "purchase"
        else:
            with pytest.raises(HTTPException) as exc:
                asyncio.run(task)
            assert exc.value.status_code == 502
        assert ai.await_count == 2


def test_purchases_beside_recipe() -> None:
    from backend.modules.recipes.schemas import RecipeAIResponse

    recipe = draft(False, True).model_dump(mode="json")
    purchases: list[object] = recipe.pop("purchases")
    for items in ([], purchases):
        result = RecipeAIResponse.model_validate({"recipe": recipe, "purchases": items})
        assert result.recipe and len(result.recipe.purchases) == len(items)


def test_onion_head_is_one_piece() -> None:
    raw = draft(False, True).model_dump(mode="json")
    raw["purchases"] = [{"name": "Лук", "quantity": 1, "unit": "головка"}]
    parsed = RecipeDraft.model_validate(raw)
    assert parsed.purchases[0].unit == "pcs"
    assert parsed.purchases[0].quantity == 1
