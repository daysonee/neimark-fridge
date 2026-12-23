from decimal import Decimal

from fastapi import HTTPException
from pydantic import ValidationError

from backend.models import Product
from backend.modules.recipes.schemas import (
    PurchaseDraft,
    PurchaseIngredient,
    RecipeIngredient,
)

# Только взаимозаменяемые названия. Вид, жирность и обработку сохраняем.
_ALIASES = {
    "шампиньон": "шампиньоны",
    "грибы шампиньоны": "шампиньоны",
    "вешенка": "вешенки",
    "вешенки грибы": "вешенки",
    "томат": "помидоры",
    "томаты": "помидоры",
    "помидор": "помидоры",
    "картошка": "картофель",
    "яйцо": "яйца",
    "куриные яйца": "яйца",
    "куриное яйцо": "яйца",
    "лук репчатый": "лук",
}


def _key(item: Product | PurchaseDraft) -> tuple[str, str]:
    """Учитываем перестановки слов и известные синонимы в тех же единицах."""
    words = item.name.casefold().replace("ё", "е").split()
    name = " ".join(sorted(words))
    return _ALIASES.get(name, name), item.unit


def reconcile_purchases(
    ingredients: list[RecipeIngredient],
    purchases: list[PurchaseDraft],
    products: list[Product],
    user_id: int,
) -> list[RecipeIngredient | PurchaseIngredient]:
    """Распределяет покупки по разрешённым партиям в порядке выдачи."""
    selected = {item.product_id: item.model_copy() for item in ingredients}
    missing: dict[tuple[str, str], Decimal] = {}
    for purchase in purchases:
        key = _key(purchase)
        missing[key] = missing.get(key, Decimal(0)) + purchase.quantity

    for product in products:
        key = _key(product)
        remaining = missing.get(key)
        if not remaining:
            continue
        item = selected.get(product.id)
        used = item.quantity if item else Decimal(0)
        extra = min(product.available_quantity - used, remaining)
        if extra <= 0:
            continue
        if item:
            item.quantity += extra
        else:
            selected[product.id] = RecipeIngredient.model_validate(
                {
                    "product_id": product.id,
                    "name": product.name,
                    "unit": product.unit,
                    "quantity": extra,
                    "status": "own"
                    if product.owner_id == user_id
                    else "neighbor_request",
                }
            )
        missing[key] -= extra

    result: list[RecipeIngredient | PurchaseIngredient] = list(selected.values())
    for purchase in purchases:
        key = _key(purchase)
        quantity = missing.pop(key, None)
        if quantity:
            try:
                result.append(
                    PurchaseIngredient(
                        name=purchase.name, unit=purchase.unit, quantity=quantity
                    )
                )
            except ValidationError as error:
                raise HTTPException(
                    502, "ИИ превысил допустимый объём покупки"
                ) from error

    if len(result) > 30:
        raise HTTPException(
            502, "После подбора партий в рецепте больше 30 ингредиентов"
        )
    return result
