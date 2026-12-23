import asyncio
import json
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Product, User
from backend.modules.recipes import service
from backend.modules.recipes.schemas import RecipeDraft, RecipeRequest


def candidate(step: str, *, neighbor: bool = False, buy: bool = False) -> str:
    items = [{"product_id": 1, "quantity": 2}]
    if neighbor:
        items.append({"product_id": 2, "quantity": 100})
    return json.dumps(
        {
            "recipe": {
                "title": "Омлет" if neighbor else "Глазунья",
                "cooking_minutes": 10,
                "ingredients": items,
                "purchases": [{"name": "Сыр", "quantity": 20, "unit": "g"}]
                if buy
                else [],
                "steps": [step],
            }
        }
    )


GOOD = candidate(
    "Взбейте яйца с молоком, посыпьте сыром и запеките до готовности.",
    neighbor=True,
    buy=True,
)


def stock() -> list[Product]:
    return [
        Product(
            id=i,
            owner_id=i,
            name=name,
            unit=unit,
            quantity=Decimal(q),
            reserved_quantity=Decimal(0),
            visibility="public",
        )
        for i, name, unit, q in [(1, "Яйца", "pcs", 3), (2, "Молоко", "ml", 200)]
    ]


@pytest.mark.parametrize(
    "bad",
    [
        candidate("Разбейте яйца и обжарьте."),
        candidate("Взбейте яйца с молоком и запеките.", neighbor=True),
        candidate("Обжарьте яйца с сыром.", buy=True),
        candidate(
            "Растопите масло и обжарьте яйца с молоком и сыром.",
            neighbor=True,
            buy=True,
        ),
        candidate(
            "Разбейте яйца прямо в горячее молоко и добавьте сыр.",
            neighbor=True,
            buy=True,
        ),
    ],
)
def test_bad_candidate_regenerated(bad: str) -> None:
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    with (
        patch.object(service, "get_available_products", return_value=stock()),
        patch.object(service, "generate_text", side_effect=[bad, GOOD]) as generate,
        patch(
            "backend.modules.recipes.quality.generate_text",
            return_value='{"issues":[]}',
        ),
    ):
        result = asyncio.run(
            service.generate_recipe(
                session,
                1,
                RecipeRequest(allow_neighbor_products=True, allow_extra_purchases=True),
            )
        )
    assert generate.await_count == 2
    retry = json.loads(generate.await_args_list[1].kwargs["user_text"])
    assert RecipeDraft.model_validate(
        retry["previous_recipe"]
    ) == RecipeDraft.model_validate(json.loads(bad)["recipe"])
    assert "посыпьте" in result.steps[0]
    assert [i.status for i in result.ingredients] == [
        "own",
        "neighbor_request",
        "purchase",
    ]


@pytest.mark.parametrize(
    "issue",
    [
        "В шагах не использован сыр",
        "Технология не подходит для омлета",
        "В списке нет лука",
    ],
)
def test_failed_review_never_returns_unverified_recipe(issue: str) -> None:
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    with (
        patch.object(service, "get_available_products", return_value=stock()),
        patch.object(service, "generate_text", return_value=GOOD) as generate,
        patch(
            "backend.modules.recipes.quality.generate_text",
            return_value=json.dumps({"issues": [issue]}),
        ) as review,
        pytest.raises(HTTPException) as exc,
    ):
        asyncio.run(
            service.generate_recipe(
                session,
                1,
                RecipeRequest(allow_neighbor_products=True, allow_extra_purchases=True),
            )
        )
    assert exc.value.status_code == 422
    assert review.await_count == generate.await_count == 2
    assert issue in generate.await_args_list[1].kwargs["user_text"]
    assert session.rollback.await_count >= 1


def test_saved_purchase_whole_pieces() -> None:
    from pydantic import ValidationError

    from backend.modules.recipes.schemas import PurchaseIngredient

    with pytest.raises(ValidationError):
        PurchaseIngredient.model_validate(
            {"name": "Яйцо", "unit": "pcs", "quantity": "0.5"}
        )


def test_saved_mixed_recipe_keeps_sources() -> None:
    from frontend.router import UNIT_LABELS, templates

    page = templates.get_template("partials/recipes.html").render(
        settings={},
        user=User(id=1),
        unit_labels=UNIT_LABELS,
        saved_recipes=[
            dict(
                id=11,
                ingredients=[
                    dict(
                        status="neighbor_request",
                        name="Молоко",
                        unit="ml",
                        quantity=100,
                        product_id=7,
                    ),
                    dict(status="purchase", name="Сыр", unit="g", quantity=30),
                ],
            )
        ],
    )
    assert "/11/cook" not in page
    assert "У соседа" in page and "Докупить" in page


def test_water_and_no_oil_are_allowed() -> None:
    from backend.modules.recipes.quality import review_recipe
    from backend.modules.recipes.schemas import RecipeAIResponse

    draft = RecipeAIResponse.model_validate_json(
        candidate("Взбейте яйца с водой, приготовьте без масла.")
    ).recipe
    assert draft
    result = service.validate_recipe(draft, stock()[:1], RecipeRequest(), 1)
    with patch(
        "backend.modules.recipes.quality.generate_text", return_value='{"issues":[]}'
    ):
        assert asyncio.run(review_recipe(result)) is None


def test_bot_recipe_waits_for_generation_and_review() -> None:
    from bot.api_client import BackendClient

    client = AsyncMock()
    api = BackendClient("http://test", "secret", timeout=30, client=client)
    client.request.return_value.status_code = 200
    from unittest.mock import Mock

    client.request.return_value.json = Mock(
        return_value={
            "title": "Омлет",
            "servings": 1,
            "cooking_minutes": 10,
            "ingredients": [],
            "steps": ["Взбить"],
        }
    )
    asyncio.run(api.generate_recipe("token", RecipeRequest()))
    assert client.request.await_args.kwargs["timeout"] >= 120


@pytest.mark.parametrize(
    "step,missing",
    [
        ("Обжарьте нарезанный лук, добавьте яйца.", "лук"),
        ("Взбейте яйца, посолите и готовьте.", "соль"),
        ("Нарежьте чеснок и добавьте к яйцам.", "чеснок"),
        ("Взбейте яйца и готовьте с молоком.", "сыр"),
    ],
)
def test_local_checks_override_false_approval(step: str, missing: str) -> None:
    from backend.modules.recipes.quality import review_recipe
    from backend.modules.recipes.schemas import RecipeAIResponse

    draft = RecipeAIResponse.model_validate_json(
        candidate(step, neighbor=True, buy=True)
    ).recipe
    assert draft
    options = RecipeRequest(allow_neighbor_products=True, allow_extra_purchases=True)
    result = service.validate_recipe(draft, stock(), options, 1)
    with patch(
        "backend.modules.recipes.quality.generate_text", return_value='{"issues":[]}'
    ):
        problem = asyncio.run(review_recipe(result))
    assert problem and missing in problem.casefold()


@pytest.mark.parametrize(
    "name,step",
    [
        ("Рис", "Промойте рис, обжарьте несколько минут, подавайте."),
        ("Яйца", "Взбейте яйца. Приготовьте омлет до полной готовности."),
    ],
)
def test_incomplete_cooking_is_not_approved(name: str, step: str) -> None:
    from backend.modules.recipes.quality import check_steps
    from backend.modules.recipes.schemas import RecipeResponse

    recipe = RecipeResponse.model_validate(
        dict(
            title="Жареный рис" if name == "Рис" else "Омлет",
            servings=1,
            cooking_minutes=10,
            ingredients=[dict(product_id=1, name=name, unit="g", quantity=100)],
            steps=[step],
        )
    )
    assert check_steps(recipe)


def test_unlisted_broth_alternative_is_removed() -> None:
    from backend.modules.recipes.schemas import RecipeDraft

    draft = RecipeDraft.model_validate(
        {
            "title": "Рис",
            "cooking_minutes": 25,
            "ingredients": [{"product_id": 1, "quantity": 100}],
            "steps": ["Добавьте немного воды или бульона.", "Варите рис до мягкости."],
        }
    )
    rice = Product(
        id=1,
        owner_id=1,
        name="Рис",
        unit="g",
        quantity=Decimal(150),
        reserved_quantity=Decimal(0),
    )
    result = service.validate_recipe(draft, [rice], RecipeRequest(), 1)
    assert result.steps[0] == "Добавьте немного воды."
