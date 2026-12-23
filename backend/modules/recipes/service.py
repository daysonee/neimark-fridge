import json
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Product, User
from backend.modules.ai.client import generate_text
from backend.modules.ai.prompts import RECIPE_GENERATION_PROMPT
from backend.modules.ai.service import extract_json
from backend.modules.recipes.matching import reconcile_purchases
from backend.modules.recipes.quality import omit_unlisted_broth, review_recipe
from backend.modules.recipes.schemas import (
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
    limit: int | None = 30,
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
        .execution_options(populate_existing=True)
    )
    order = [Product.expires_on.asc().nulls_last()] if prioritize_expiring else []
    if ids is None and allow_neighbor_products:
        # Чередуем свои и соседские партии, отдавая свободные места другой группе.
        rank = func.row_number().over(partition_by=own, order_by=[*order, Product.id])
        statement = statement.order_by(rank, own.desc())
    else:
        statement = statement.order_by(*order, Product.id)
    if ids is None:
        statement = statement.limit(limit)
    else:
        statement = statement.where(Product.id.in_(ids))
    result = await session.scalars(statement)
    return list(result.all())


def build_recipe_prompt(
    products: list[Product], data: RecipeRequest, user_id: int
) -> str:
    """Формирует входные данные для нейросети"""

    own = [p.id for p in products if p.owner_id == user_id]
    neighbors = [p.id for p in products if p.owner_id != user_id]
    instructions = []
    if own:
        instructions.append(f"Используй свой продукт из ID {own}.")
    if neighbors and data.allow_neighbor_products:
        instructions.append(
            f"Включи в ingredients продукт соседа из ID {neighbors} "
            "и используй его в шагах приготовления."
        )
    if data.allow_extra_purchases:
        instructions.append(
            "Выбери блюдо, для которого нужно докупить недостающий ингредиент. "
            "Добавь в purchases новый продукт, которого нет в products, "
            "и используй его в шагах. Не повторяй в покупках имеющиеся продукты."
        )
    else:
        instructions.append("Покупки запрещены. Верни purchases=[].")
    instructions.append("В quantity пиши только число без единиц измерения.")
    return json.dumps(
        {
            "instructions": " ".join(instructions),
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
    ingredients: list[RecipeIngredient] = []
    total = len(draft.ingredients) + len(draft.purchases)
    if not 1 <= total <= 30 or (draft.purchases and not data.allow_extra_purchases):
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
        if (
            product is None
            or item.product_id in used_ids
            or (
                product.owner_id != user_id
                and (not data.allow_neighbor_products or product.visibility != "public")
            )
        ):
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
    eligible = [
        p
        for p in products
        if p.owner_id == user_id
        or (data.allow_neighbor_products and p.visibility == "public")
    ]
    resolved = reconcile_purchases(ingredients, draft.purchases, eligible, user_id)

    return omit_unlisted_broth(
        RecipeResponse(
            title=draft.title,
            servings=data.servings,
            cooking_minutes=draft.cooking_minutes,
            ingredients=resolved,
            steps=draft.steps,
        )
    )


def check_sources(
    recipe: RecipeResponse, products: list[Product], data: RecipeRequest, user_id: int
) -> str | None:
    sources = {i.status for i in recipe.ingredients}
    missing = []
    if any(p.owner_id == user_id for p in products) and "own" not in sources:
        missing.append("свой продукт")
    if (
        data.allow_neighbor_products
        and any(p.owner_id != user_id for p in products)
        and "neighbor_request" not in sources
    ):
        missing.append("продукт соседа (own=false)")
    if data.allow_extra_purchases and "purchase" not in sources:
        missing.append("покупку нового ингредиента в purchases")
    if missing:
        return "Добавь в рецепт и шаги: " + ", ".join(missing)
    return None


async def generate_recipe(
    session: AsyncSession, user_id: int, data: RecipeRequest
) -> RecipeResponse:
    """Проверяем рецепт вне транзакции, затем сверяем использованные партии."""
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
        limit=None if data.allow_extra_purchases else 30,
    )
    if not products and not data.allow_extra_purchases:
        raise HTTPException(422, "Нет доступных продуктов для приготовления")
    # За пределами первых 30 позиций партии нужны только для сверки покупок.
    user_text = build_recipe_prompt(products[:30], data, user_id)
    snapshot = {
        p.id: Product(
            id=p.id,
            owner_id=p.owner_id,
            name=p.name,
            unit=p.unit,
            visibility=p.visibility,
            quantity=p.quantity,
            reserved_quantity=p.reserved_quantity,
        )
        for p in products
    }
    await session.rollback()
    stock = list(snapshot.values())
    shown = set(list(snapshot)[:30])
    issue: str | None
    for attempt in range(2):
        content = await generate_text(
            system_prompt=RECIPE_GENERATION_PROMPT, user_text=user_text
        )
        draft = None
        try:
            draft = RecipeAIResponse.model_validate_json(extract_json(content)).recipe
            if draft is None:
                raise HTTPException(422, "Не удалось подобрать подходящий рецепт")
            if any(item.product_id not in shown for item in draft.ingredients):
                raise HTTPException(502, "ИИ предложил неизвестный продукт")
            recipe = validate_recipe(draft, stock, data, user_id)
        except ValidationError:
            issue = (
                'Исправь формат. Пример покупки: {"name":"Лук","quantity":1,'
                '"unit":"pcs"}. Используй только pcs, g или ml. '
                "Каждая покупка должна быть объектом, а не строкой."
            )
            failure = HTTPException(502, "Не удалось распознать структуру рецепта")
        except HTTPException as error:
            if error.status_code != 502:
                raise
            failure = error
            issue = str(error.detail)
        else:
            issue = check_sources(recipe, stock, data, user_id)
            if not issue:
                issue = await review_recipe(recipe)
            if not issue:
                break
            failure = HTTPException(
                422,
                "Не удалось составить согласованный рецепт с выбранными "
                "ингредиентами. Измените параметры или повторите попытку.",
            )
        if attempt:
            raise failure
        payload = json.loads(user_text)
        if draft is not None:
            payload["previous_recipe"] = draft.model_dump(
                mode="json", exclude_unset=True
            )
        payload["correction"] = issue
        user_text = json.dumps(payload, ensure_ascii=False)

    requested = {i.product_id for i in recipe.ingredients if i.product_id is not None}
    current = await get_available_products(
        session,
        user_id,
        requested,
        allow_neighbor_products=data.allow_neighbor_products,
    )
    if {p.id for p in current} != requested or any(
        (p.owner_id, p.name, p.unit, p.available_quantity)
        != (
            snapshot[p.id].owner_id,
            snapshot[p.id].name,
            snapshot[p.id].unit,
            snapshot[p.id].available_quantity,
        )
        for p in current
    ):
        raise HTTPException(409, "Запасы изменились. Повторите генерацию")
    return recipe
