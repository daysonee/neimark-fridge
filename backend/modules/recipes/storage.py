from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models import (
    Product,
    Recipe,
    RecipeCook,
    RecipeIngredient,
)
from backend.modules.history.service import add_history_event
from backend.modules.products.service import validate_piece_quantity
from backend.modules.recipes.schemas import (
    IngredientDraft,
    RecipeCookRequest,
    RecipeCookResponse,
    RecipeCreate,
    SavedRecipeResponse,
)
from backend.modules.recipes.schemas import RecipeIngredient as IngredientRead
from backend.modules.recipes.service import get_available_products


def recipe_to_response(recipe: Recipe) -> SavedRecipeResponse:
    """Преобразует сохранённый рецепт в схему ответа"""

    return SavedRecipeResponse.model_validate(
        {
            "id": recipe.id,
            "title": recipe.title,
            "servings": recipe.servings,
            "cooking_minutes": recipe.cooking_minutes,
            "steps": recipe.steps,
            "created_at": recipe.created_at,
            "ingredients": [
                {
                    "product_id": item.product_id,
                    "name": item.product_name,
                    "quantity": item.quantity,
                    "unit": item.unit,
                    "status": item.status,
                }
                for item in recipe.ingredients
            ],
        }
    )


def get_quantities(ingredients: list[IngredientDraft]) -> dict[int, Decimal]:
    """Проверяет отсутствие повторяющихся ингредиентов"""

    quantities = {item.product_id: item.quantity for item in ingredients}
    if len(quantities) != len(ingredients):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Ингредиенты не должны повторяться",
        )
    return quantities


async def save_recipe(
    session: AsyncSession,
    user_id: int,
    data: RecipeCreate,
) -> SavedRecipeResponse:
    """Сохраняет рецепт и проверяет принадлежность продуктов"""

    linked = [item for item in data.ingredients if isinstance(item, IngredientRead)]
    quantities = get_quantities(list(linked))
    products = (
        await get_available_products(
            session,
            user_id,
            set(quantities),
            allow_neighbor_products=any(
                item.status == "neighbor_request" for item in linked
            ),
        )
        if linked
        else []
    )

    available = {product.id: product for product in products}
    recipe = Recipe(
        user_id=user_id,
        title=data.title,
        servings=data.servings,
        cooking_minutes=data.cooking_minutes,
        steps=data.steps,
        ingredients=[],
    )

    for item in data.ingredients:
        if item.status == "purchase":
            recipe.ingredients.append(
                RecipeIngredient(
                    status=item.status,
                    product_name=item.name,
                    quantity=item.quantity,
                    unit=item.unit,
                )
            )
            continue
        product = available.get(item.product_id)
        if product is None or (product.owner_id == user_id) != (item.status == "own"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Один из продуктов больше недоступен",
            )
        if product.name != item.name or product.unit != item.unit:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Данные продукта изменились",
            )
        validate_piece_quantity(product, item.quantity)
        if item.quantity > product.available_quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Недостаточно продукта «{product.name}»",
            )
        recipe.ingredients.append(
            RecipeIngredient(
                status=item.status,
                product_id=product.id,
                product_name=product.name,
                quantity=item.quantity,
                unit=product.unit,
            )
        )

    session.add(recipe)
    await session.flush()
    result = recipe_to_response(recipe)
    await session.commit()
    return result


async def get_saved_recipes(
    session: AsyncSession,
    user_id: int,
    limit: int = 50,
    offset: int = 0,
) -> list[SavedRecipeResponse]:
    """Возвращает сохранённые рецепты пользователя"""

    statement = (
        select(Recipe)
        .where(Recipe.user_id == user_id)
        .options(selectinload(Recipe.ingredients))
        .order_by(Recipe.created_at.desc(), Recipe.id.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await session.scalars(statement)
    return [recipe_to_response(recipe) for recipe in result.all()]


async def cook_recipe(
    session: AsyncSession,
    user_id: int,
    recipe_id: int,
    data: RecipeCookRequest,
) -> RecipeCookResponse:
    """Подтверждает приготовление и списывает ингредиенты"""

    statement = (
        select(Recipe)
        .where(
            Recipe.id == recipe_id,
            Recipe.user_id == user_id,
        )
        .options(selectinload(Recipe.ingredients))
        .with_for_update()
    )

    recipe = await session.scalar(statement)

    if recipe is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Рецепт не найден",
        )

    if any(item.status != "own" for item in recipe.ingredients):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Списать ингредиенты можно только для рецепта из своих продуктов",
        )

    quantities = get_quantities(data.ingredients)

    stored_quantities = {
        str(product_id): str(quantity.normalize())
        for product_id, quantity in quantities.items()
    }

    previous_cook = await session.scalar(
        select(RecipeCook).where(RecipeCook.request_id == data.request_id)
    )

    if previous_cook is not None:
        if (
            previous_cook.recipe_id != recipe.id
            or previous_cook.quantities != stored_quantities
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Идентификатор операции уже использован",
            )

        return RecipeCookResponse(
            recipe_id=recipe.id,
            request_id=data.request_id,
            message="Приготовление уже подтверждено",
        )

    ingredients = {item.product_id: item for item in recipe.ingredients}

    if set(quantities) != set(ingredients):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Список ингредиентов не соответствует рецепту",
        )

    product_statement = (
        select(Product)
        .where(
            Product.owner_id == user_id,
            Product.id.in_(quantities.keys()),
        )
        .order_by(Product.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    result = await session.scalars(product_statement)
    products = list(result.all())

    if len(products) != len(ingredients):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Один из ингредиентов недоступен",
        )

    today = datetime.now(ZoneInfo("Europe/Moscow")).date()

    for product in products:
        ingredient = ingredients[product.id]
        quantity = quantities[product.id]

        if product.name != ingredient.product_name or product.unit != ingredient.unit:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Данные ингредиента изменились",
            )

        if product.expires_on is not None and product.expires_on < today:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Истёк срок годности продукта «{product.name}»",
            )

        validate_piece_quantity(product, quantity)

        if quantity > product.available_quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Недостаточно продукта «{product.name}»",
            )

    for product in products:
        quantity_before = product.quantity
        product.quantity -= quantities[product.id]

        add_history_event(
            session=session,
            product=product,
            actor_id=user_id,
            event_type="consumed",
            quantity_before=quantity_before,
            comment=f"Приготовлено блюдо «{recipe.title}»",
        )

    session.add(
        RecipeCook(
            recipe_id=recipe.id,
            request_id=data.request_id,
            quantities=stored_quantities,
        )
    )

    try:
        await session.commit()
    except IntegrityError as error:
        await session.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Конфликт при подтверждении приготовления",
        ) from error

    return RecipeCookResponse(
        recipe_id=recipe_id,
        request_id=data.request_id,
        message="Ингредиенты успешно списаны",
    )
