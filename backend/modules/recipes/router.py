from fastapi import APIRouter, Query, status

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.recipes.schemas import (
    RecipeCookRequest,
    RecipeCookResponse,
    RecipeCreate,
    RecipeRequest,
    RecipeResponse,
    SavedRecipeResponse,
)
from backend.modules.recipes.service import generate_recipe
from backend.modules.recipes.storage import (
    cook_recipe,
    get_saved_recipes,
    save_recipe,
)

router = APIRouter(prefix="/recipes", tags=["Recipes"])


@router.post("/generate")
async def generate_user_recipe(
    data: RecipeRequest,
    user: CurrentUser,
    session: SessionDep,
) -> RecipeResponse:
    """Генерирует рецепт из доступных продуктов пользователя"""

    return await generate_recipe(session, user.id, data)


@router.post("", status_code=status.HTTP_201_CREATED)
async def save_user_recipe(
    data: RecipeCreate,
    user: CurrentUser,
    session: SessionDep,
) -> SavedRecipeResponse:
    """Сохраняет рецепт пользователя"""

    return await save_recipe(session, user.id, data)


@router.get("")
async def list_user_recipes(
    user: CurrentUser,
    session: SessionDep,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[SavedRecipeResponse]:
    """Возвращает сохранённые рецепты пользователя"""

    return await get_saved_recipes(
        session,
        user.id,
        limit,
        offset,
    )


@router.post("/{recipe_id}/cook")
async def cook_user_recipe(
    recipe_id: int,
    data: RecipeCookRequest,
    user: CurrentUser,
    session: SessionDep,
) -> RecipeCookResponse:
    """Подтверждает приготовление и списывает ингредиенты"""

    return await cook_recipe(
        session,
        user.id,
        recipe_id,
        data,
    )
