from fastapi import APIRouter

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.recipes.schemas import RecipeRequest, RecipeResponse
from backend.modules.recipes.service import generate_recipe

router = APIRouter(prefix="/recipes", tags=["Recipes"])


@router.post("/generate")
async def generate_user_recipe(
    data: RecipeRequest, user: CurrentUser, session: SessionDep
) -> RecipeResponse:
    """Генерирует рецепт из доступных продуктов пользователя"""

    return await generate_recipe(session, user.id, data)
