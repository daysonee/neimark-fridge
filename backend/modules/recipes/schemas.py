from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.modules.products.schemas import PositiveQuantity, Unit

CookingStep = Annotated[str, Field(min_length=1, max_length=500)]


class RecipeRequest(BaseModel):
    """Параметры генерации рецепта"""

    model_config = ConfigDict(extra="forbid")
    servings: int = Field(default=1, ge=1, le=6)
    max_cooking_minutes: int = Field(default=60, ge=5, le=180)


class IngredientDraft(BaseModel):
    """Ингредиент, предложенный нейросетью"""

    model_config = ConfigDict(extra="forbid")
    product_id: int = Field(gt=0)
    quantity: PositiveQuantity


class RecipeDraft(BaseModel):
    """Предварительный рецепт от нейросети"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )
    title: str = Field(min_length=1, max_length=150)
    cooking_minutes: int = Field(ge=1, le=180)
    ingredients: list[IngredientDraft] = Field(min_length=1, max_length=30)
    steps: list[CookingStep] = Field(min_length=1, max_length=15)


class RecipeAIResponse(BaseModel):
    """Структура ответа нейросети"""

    model_config = ConfigDict(extra="forbid")
    recipe: RecipeDraft | None


class RecipeIngredient(IngredientDraft):
    """Проверенный ингредиент рецепта"""

    name: str
    unit: Unit
    status: Literal["own"] = "own"


class RecipeResponse(BaseModel):
    """Готовый рецепт для пользователя"""

    title: str
    servings: int
    cooking_minutes: int
    ingredients: list[RecipeIngredient]
    steps: list[CookingStep]
