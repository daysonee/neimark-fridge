import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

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


def normalize_ai_unit(value: str) -> str:
    unit = value.strip().lower().removesuffix(".")
    return {"мл": "ml", "г": "g", "шт": "pcs"}.get(unit, unit)


def split_ai_quantity(item: object) -> object:
    """Разделяет число и суффикс единицы только во входном ответе модели."""
    if not isinstance(item, dict):
        return item
    if isinstance(item.get("unit"), str):
        unit = normalize_ai_unit(item["unit"])
        if unit in {"головка", "головки", "головок"} and str(
            item.get("name", "")
        ).strip().casefold() in {"лук", "репчатый лук", "лук репчатый", "чеснок"}:
            unit = "pcs"
        item = {**item, "unit": unit}
    if not isinstance(item.get("quantity"), str):
        return item
    match = re.fullmatch(
        r"\s*(\d+(?:[.,]\d+)?)\s*(ml|мл|g|г|pcs|шт\.?)\s*",
        item["quantity"],
        re.IGNORECASE,
    )
    if not match:
        return item
    number, suffix = match.groups()
    unit = normalize_ai_unit(suffix)
    if item.get("unit") not in (None, unit):
        raise ValueError("Единица измерения не совпадает с количеством")
    return {**item, "quantity": number.replace(",", "."), "unit": unit}


class RecipeDraft(BaseModel):
    """Предварительный рецепт от нейросети"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )
    title: str = Field(min_length=1, max_length=150)
    cooking_minutes: int = Field(ge=1, le=180)
    ingredients: list[
        Annotated[AIIngredientDraft, BeforeValidator(split_ai_quantity)]
    ] = Field(max_length=30)
    purchases: list[Annotated[PurchaseDraft, BeforeValidator(split_ai_quantity)]] = (
        Field(default_factory=list, max_length=30)
    )
    steps: list[CookingStep] = Field(min_length=1, max_length=15)


class RecipeAIResponse(BaseModel):
    """Структура ответа нейросети"""

    model_config = ConfigDict(extra="forbid")
    recipe: RecipeDraft | None

    @model_validator(mode="before")
    @classmethod
    def nest_purchases(cls, data: object) -> object:
        """Модель иногда возвращает purchases на одном уровне с recipe."""
        if isinstance(data, dict) and "purchases" in data:
            recipe = data.get("recipe")
            if isinstance(recipe, dict) and "purchases" not in recipe:
                fields = data.copy()
                fields["recipe"] = {**recipe, "purchases": fields.pop("purchases")}
                return fields
        return data


class RecipeIngredient(IngredientDraft):
    """Проверенный ингредиент рецепта"""

    name: str
    unit: Unit
    status: Literal["own", "neighbor_request"] = "own"


class PurchaseIngredient(PurchaseDraft):
    """Ингредиент рецепта, который нужно купить"""

    status: Literal["purchase"] = "purchase"
    product_id: None = None

    @model_validator(mode="after")
    def whole_pieces(self) -> "PurchaseIngredient":
        if self.unit == "pcs" and self.quantity != self.quantity.to_integral_value():
            raise ValueError("Штучный продукт должен иметь целое количество")
        return self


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
