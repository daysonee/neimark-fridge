import json
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Product, User
from backend.modules.ai.client import generate_text
from backend.modules.ai.prompts import RECIPE_GENERATION_PROMPT
from backend.modules.ai.service import extract_json
from backend.modules.recipes.schemas import (
    PurchaseIngredient,
    RecipeAIResponse,
    RecipeDraft,
    RecipeIngredient,
    RecipeRequest,
    RecipeResponse,
)
from backend.modules.users.service import get_settings


async def get_available_products(
    session: AsyncSession,
    user_id: int,
    ids: set[int] | None = None,
    *,
    allow_neighbor_products: bool = False,
    prioritize_expiring: bool = True,
) -> list[Product]:
    """Выбирает доступные продукты из разрешённых источников"""
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    own = Product.owner_id == user_id
    visible = own
    if allow_neighbor_products:
        fridge_id = select(User.fridge_id).where(User.id == user_id).scalar_subquery()
        members = select(User.id).where(User.fridge_id == fridge_id)
        visible = or_(
            own,
            and_(Product.visibility == "public", Product.owner_id.in_(members)),
        )

    statement = (
        select(Product)
        .where(
            visible,
            Product.quantity > Product.reserved_quantity,
            or_(
                Product.expires_on.is_(None),
                Product.expires_on >= today,
            ),
        )
        .order_by(own.desc())
        .execution_options(populate_existing=True)
    )
    if prioritize_expiring:
        statement = statement.order_by(Product.expires_on.asc().nulls_last())
    statement = statement.order_by(Product.id)
    if ids is None:
        statement = statement.limit(30)
    else:
        statement = statement.where(Product.id.in_(ids))
    result = await session.scalars(statement)
    return list(result.all())


def build_recipe_prompt(
    products: list[Product], data: RecipeRequest, user_id: int
) -> str:
    """Формирует входные данные для нейросети"""

    return json.dumps(
        {
            **data.model_dump(),
            "products": [
                {
                    "product_id": product.id,
                    "own": product.owner_id == user_id,
                    "name": product.name,
                    "quantity": str(product.available_quantity),
                    "unit": product.unit,
                    "expires_on": (
                        product.expires_on.isoformat() if product.expires_on else None
                    ),
                }
                for product in products
            ],
        },
        ensure_ascii=False,
    )


def validate_recipe(
    draft: RecipeDraft, products: list[Product], data: RecipeRequest, user_id: int
) -> RecipeResponse:
    """Проверяет предложенный рецепт по реальным остаткам"""

    available = {product.id: product for product in products}
    ingredients: list[RecipeIngredient | PurchaseIngredient] = []
    total = len(draft.ingredients) + len(draft.purchases)
    if total > 30 or (draft.purchases and not data.allow_extra_purchases):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="ИИ предложил недопустимый список покупок",
        )
    used_ids: set[int] = set()
    if draft.cooking_minutes > data.max_cooking_minutes:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="ИИ превысил допустимое время приготовления",
        )

    for item in draft.ingredients:
        product = available.get(item.product_id)
        if product is None or item.product_id in used_ids:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="ИИ предложил недопустимый ингредиент",
            )
        if item.unit is not None and item.unit != product.unit:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="ИИ изменил единицу измерения продукта. Попробуйте ещё раз.",
            )
        if item.quantity > product.available_quantity:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="ИИ превысил доступное количество продукта",
            )
        if product.unit == "pcs" and item.quantity != item.quantity.to_integral_value():
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Некорректное количество штучного продукта",
            )
        used_ids.add(item.product_id)
        ingredients.append(
            RecipeIngredient.model_validate(
                {
                    "product_id": product.id,
                    "name": product.name,
                    "quantity": item.quantity,
                    "unit": product.unit,
                    "status": "own"
                    if product.owner_id == user_id
                    else "neighbor_request",
                }
            )
        )

    for purchase in draft.purchases:
        if (
            purchase.unit == "pcs"
            and purchase.quantity != purchase.quantity.to_integral_value()
        ):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Некорректное количество штучного продукта",
            )
        ingredients.append(PurchaseIngredient.model_validate(purchase.model_dump()))

    return RecipeResponse(
        title=draft.title,
        servings=data.servings,
        cooking_minutes=draft.cooking_minutes,
        ingredients=ingredients,
        steps=draft.steps,
    )


async def generate_recipe(
    session: AsyncSession, user_id: int, data: RecipeRequest
) -> RecipeResponse:
    """Генерирует рецепт и повторно проверяет доступность ингредиентов"""
    settings = await get_settings(session, user_id)
    defaults = settings.model_dump(include=set(RecipeRequest.model_fields))
    data = RecipeRequest.model_validate(
        {**defaults, **data.model_dump(exclude_unset=True)}
    )
    products = await get_available_products(
        session,
        user_id,
        allow_neighbor_products=data.allow_neighbor_products,
        prioritize_expiring=data.prioritize_expiring,
    )
    if not products:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Нет доступных продуктов для приготовления",
        )
    user_text = build_recipe_prompt(products, data, user_id)
    snapshot = {
        product.id: (
            product.name,
            product.unit,
            product.available_quantity,
        )
        for product in products
    }
    await session.rollback()
    content = await generate_text(
        system_prompt=RECIPE_GENERATION_PROMPT,
        user_text=user_text,
    )
    try:
        result = RecipeAIResponse.model_validate_json(extract_json(content))
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Не удалось распознать структуру рецепта",
        ) from error
    if result.recipe is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Не удалось подобрать подходящий рецепт",
        )

    requested = {item.product_id for item in result.recipe.ingredients}
    if not requested.issubset(snapshot):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="ИИ предложил неизвестный продукт",
        )
    current = await get_available_products(
        session,
        user_id,
        requested,
        allow_neighbor_products=data.allow_neighbor_products,
    )

    if len(current) != len(requested) or any(
        snapshot[product.id]
        != (
            product.name,
            product.unit,
            product.available_quantity,
        )
        for product in current
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Запасы изменились. Повторите генерацию",
        )

    return validate_recipe(result.recipe, current, data, user_id)
