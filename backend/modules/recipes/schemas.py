from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.modules.products.schemas import PositiveQuantity, Unit

CookingStep = Annotated[str, Field(min_length=1, max_length=500)]


class RecipeRequest(BaseModel):
    """Параметры генерации рецепта"""

    model_config = ConfigDict(extra="forbid")
    servings: int = Field(default=1, ge=1, le=6)
    max_cooking_minutes: int = Field(default=60, ge=5, le=180)
    allow_neighbor_products: bool = False
    allow_extra_purchases: bool = False
    prioritize_expiring: bool = True


class IngredientDraft(BaseModel):
    """Ингредиент, предложенный нейросетью"""

    model_config = ConfigDict(extra="forbid")
    product_id: int = Field(gt=0)
    quantity: PositiveQuantity


class PurchaseDraft(BaseModel):
    """Предложенный нейросетью ингредиент для покупки"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    unit: Unit
    quantity: PositiveQuantity


class AIIngredientDraft(IngredientDraft):
    """Модель иногда дублирует единицу измерения исходного продукта."""

    unit: Unit | None = None


class RecipeDraft(BaseModel):
    """Предварительный рецепт от нейросети"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )
    title: str = Field(min_length=1, max_length=150)
    cooking_minutes: int = Field(ge=1, le=180)
    ingredients: list[AIIngredientDraft] = Field(min_length=1, max_length=30)
    purchases: list[PurchaseDraft] = Field(default_factory=list, max_length=30)
    steps: list[CookingStep] = Field(min_length=1, max_length=15)


class RecipeAIResponse(BaseModel):
    """Структура ответа нейросети"""

    model_config = ConfigDict(extra="forbid")
    recipe: RecipeDraft | None


class RecipeIngredient(IngredientDraft):
    """Проверенный ингредиент рецепта"""

    name: str
    unit: Unit
    status: Literal["own", "neighbor_request"] = "own"


class PurchaseIngredient(PurchaseDraft):
    """Ингредиент рецепта, который нужно купить"""

    status: Literal["purchase"] = "purchase"
    product_id: None = None


class RecipeResponse(BaseModel):
    """Готовый рецепт для пользователя"""

    title: str
    servings: int
    cooking_minutes: int
    ingredients: list[RecipeIngredient | PurchaseIngredient]
    steps: list[CookingStep]


class RecipeCreate(BaseModel):
    """Данные для сохранения рецепта"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )
    title: str = Field(min_length=1, max_length=150)
    servings: int = Field(ge=1, le=6)
    cooking_minutes: int = Field(ge=1, le=180)
    ingredients: list[RecipeIngredient | PurchaseIngredient] = Field(
        min_length=1,
        max_length=30,
    )
    steps: list[CookingStep] = Field(min_length=1, max_length=15)


class SavedRecipeResponse(RecipeResponse):
    """Сохраненный рецепт пользователя"""

    id: int
    created_at: datetime


class RecipeCookRequest(BaseModel):
    """Фактические количества использованных ингредиентов"""

    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    ingredients: list[IngredientDraft] = Field(
        min_length=1,
        max_length=30,
    )


class RecipeCookResponse(BaseModel):
    """Результат приготовления рецепта"""

    recipe_id: int
    request_id: UUID
    message: str
