import asyncio
from collections.abc import Iterator
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import JSON, Integer, MetaData, create_engine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from backend.core.database import Base
from backend.models import Product, Recipe, RecipeIngredient, User
from backend.modules.recipes.schemas import RecipeCookRequest, RecipeCreate
from backend.modules.recipes.storage import cook_recipe, get_saved_recipes, save_recipe


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    metadata = MetaData()
    for name in (
        "fridges",
        "users",
        "products",
        "recipes",
        "recipe_ingredients",
        "recipe_cooks",
        "history_events",
    ):
        table = Base.metadata.tables[name].to_metadata(metadata)
        table.c.id.type = Integer()
    metadata.tables["recipes"].c.steps.type = JSON()
    metadata.tables["recipe_cooks"].c.quantities.type = JSON()
    metadata.create_all(engine)
    with Session(engine) as db:
        for uid, fridge in [(1, 1), (2, 1), (3, 2)]:
            db.add(User(id=uid, telegram_id=uid, fridge_id=fridge, name=str(uid)))
            db.add(
                Product(
                    id=uid,
                    owner_id=uid,
                    name="Яйца",
                    quantity=Decimal(3),
                    reserved_quantity=Decimal(0),
                    unit="pcs",
                    visibility="public",
                )
            )
        db.commit()
        yield db


@pytest.fixture
def session(db: Session) -> AsyncSession:
    adapter = AsyncMock(spec=AsyncSession)
    for name in ("scalar", "scalars", "flush", "commit", "add"):
        getattr(adapter, name).side_effect = getattr(db, name)
    return adapter


def recipe(*items: dict[str, object]) -> RecipeCreate:
    return RecipeCreate.model_validate(
        dict(
            title="Омлет",
            servings=1,
            cooking_minutes=10,
            steps=["Приготовить омлет"],
            ingredients=items,
        )
    )


def eggs(pid: int, source: str) -> dict[str, object]:
    return dict(product_id=pid, name="Яйца", quantity=1, unit="pcs", status=source)


@pytest.mark.parametrize("mixed", [False, True])
def test_save_and_read_sources(session: AsyncSession, mixed: bool) -> None:
    items = [eggs(1, "own"), eggs(2, "neighbor_request")] if mixed else []
    items.extend(
        dict(name=name, quantity=5, unit="g", status="purchase")
        for name in ("Сыр", "Масло")
    )
    data = recipe(*items)
    saved = asyncio.run(save_recipe(session, 1, data))
    assert saved.ingredients == data.ingredients
    assert asyncio.run(get_saved_recipes(session, 1)) == [saved]
    assert asyncio.run(get_saved_recipes(session, 2)) == []


@pytest.mark.parametrize(
    ("pid", "source", "private"),
    [
        (1, "neighbor_request", False),
        (2, "own", False),
        (2, "neighbor_request", True),
        (3, "neighbor_request", False),
    ],
)
def test_save_rechecks_access(
    session: AsyncSession,
    db: Session,
    pid: int,
    source: str,
    private: bool,
) -> None:
    if private:
        product = db.get(Product, pid)
        assert product
        product.visibility = "private"
        db.commit()
    with pytest.raises(HTTPException) as error:
        asyncio.run(save_recipe(session, 1, recipe(eggs(pid, source))))
    assert error.value.status_code == 409
    assert db.query(Recipe).count() == 0


def test_old_ingredients_default_to_own(db: Session, session: AsyncSession) -> None:
    db.add(
        Recipe(
            user_id=1,
            title="Яйца",
            servings=1,
            cooking_minutes=10,
            steps=["Сварить яйца"],
            ingredients=[
                RecipeIngredient(
                    product_id=1, product_name="Яйца", quantity=Decimal(1), unit="pcs"
                )
            ],
        )
    )
    db.commit()
    [saved] = asyncio.run(get_saved_recipes(session, 1))
    assert saved.ingredients[0].status == "own"
    request = RecipeCookRequest.model_validate(
        dict(request_id=uuid4(), ingredients=[dict(product_id=1, quantity=1)])
    )
    asyncio.run(cook_recipe(session, 1, saved.id, request))
    asyncio.run(cook_recipe(session, 1, saved.id, request))
    product = db.get(Product, 1)
    assert product and product.quantity == 2


@pytest.mark.parametrize(
    "extra",
    [
        eggs(2, "neighbor_request"),
        dict(name="Сыр", unit="g", quantity=10, status="purchase"),
    ],
)
def test_cannot_cook_own_subset(
    session: AsyncSession,
    db: Session,
    extra: dict[str, object],
) -> None:
    saved = asyncio.run(save_recipe(session, 1, recipe(eggs(1, "own"), extra)))
    request = RecipeCookRequest.model_validate(
        dict(request_id=uuid4(), ingredients=[dict(product_id=1, quantity=1)])
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(cook_recipe(session, 1, saved.id, request))
    assert error.value.status_code == 409
    assert all(product.quantity == 3 for product in db.query(Product))
