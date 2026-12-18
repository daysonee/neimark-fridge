import json
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Product
from backend.modules.ai.client import generate_text
from backend.modules.ai.prompts import RECIPE_GENERATION_PROMPT
from backend.modules.ai.service import extract_json
from backend.modules.recipes.schemas import (
    RecipeAIResponse,
    RecipeDraft,
    RecipeIngredient,
    RecipeRequest,
    RecipeResponse,
)


async def get_available_products(
    session: AsyncSession, user_id: int, ids: set[int] | None = None
) -> list[Product]:
    """Получает доступные продукты пользователя"""

    today = datetime.now(ZoneInfo("Europe/Moscow")).date()

    statement = (
        select(Product)
        .where(
            Product.owner_id == user_id,
            Product.quantity > Product.reserved_quantity,
            or_(
                Product.expires_on.is_(None),
                Product.expires_on >= today,
            ),
        )
        .order_by(
            Product.expires_on.asc().nulls_last(),
            Product.id,
        )
        .execution_options(populate_existing=True)
    )
    if ids is None:
        statement = statement.limit(30)
    else:
        statement = statement.where(Product.id.in_(ids))
    result = await session.scalars(statement)
    return list(result.all())


def build_recipe_prompt(products: list[Product], data: RecipeRequest) -> str:
    """Формирует входные данные для нейросети"""

    return json.dumps(
        {
            "servings": data.servings,
            "max_cooking_minutes": data.max_cooking_minutes,
            "products": [
                {
                    "product_id": product.id,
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
    draft: RecipeDraft, products: list[Product], data: RecipeRequest
) -> RecipeResponse:
    """Проверяет предложенный рецепт по реальным остаткам"""

    available = {product.id: product for product in products}
    ingredients: list[RecipeIngredient] = []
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
                }
            )
        )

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
    """Генерирует рецепт из собственных продуктов пользователя"""

    products = await get_available_products(session, user_id)
    if not products:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Нет доступных продуктов для приготовления",
        )
    user_text = build_recipe_prompt(products, data)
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
    current = await get_available_products(session, user_id, requested)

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

    return validate_recipe(result.recipe, current, data)
