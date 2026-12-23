from decimal import Decimal

import pytest
from fastapi import HTTPException

from backend.models import Product
from backend.modules.recipes.matching import reconcile_purchases
from backend.modules.recipes.schemas import PurchaseDraft, RecipeIngredient


def lot(pid: int, name: str, owner: int = 1) -> Product:
    return Product(
        id=pid,
        owner_id=owner,
        name=name,
        unit="g",
        quantity=Decimal("100"),
        reserved_quantity=Decimal("25.125"),
        visibility="public",
    )


def buy(name: str, amount: str) -> PurchaseDraft:
    return PurchaseDraft(name=name, quantity=Decimal(amount), unit="g")


def test_only_buy_shortfall_after_reserves_and_selected_quantity() -> None:
    selected = RecipeIngredient(
        product_id=1, name="Шампиньоны", quantity=Decimal(50), unit="g"
    )
    items = reconcile_purchases(
        [selected],
        [buy("Грибы   ШАМПИНЬОНЫ", "105"), buy("шампиньоны", "5")],
        [lot(1, "Шампиньоны"), lot(2, "Грибы шампиньоны", owner=2)],
        1,
    )
    assert [(i.product_id, i.status, i.quantity) for i in items] == [
        (1, "own", Decimal("74.875")),
        (2, "neighbor_request", Decimal("74.875")),
        (None, "purchase", Decimal("10.25")),
    ]


def test_unselected_lot_covers_alias_but_not_other_species() -> None:
    items = reconcile_purchases(
        [],
        [buy("Шампиньоны", "10"), buy("Грибы вешенки", "20")],
        [lot(7, "Грибы шампиньоны")],
        1,
    )
    assert [(i.product_id, i.name) for i in items] == [
        (7, "Грибы шампиньоны"),
        (None, "Грибы вешенки"),
    ]


def test_merge_duplicates_only_with_same_oil_and_unit() -> None:
    items = reconcile_purchases(
        [],
        [
            buy("Масло сливочное", "20"),
            buy("масло  СЛИВОЧНОЕ", "10"),
            PurchaseDraft(name="Масло сливочное", unit="ml", quantity=Decimal(5)),
            buy("Масло растительное", "5"),
        ],
        [lot(3, "Масло растительное")],
        1,
    )
    assert [(i.product_id, i.unit, i.quantity) for i in items] == [
        (3, "g", Decimal(5)),
        (None, "g", Decimal(30)),
        (None, "ml", Decimal(5)),
    ]


def test_lot_split_cannot_exceed_saved_recipe_limit() -> None:
    with pytest.raises(HTTPException) as error:
        reconcile_purchases(
            [], [buy("Рис", "3000")], [lot(i, "Рис") for i in range(1, 31)], 1
        )
    assert error.value.status_code == 502


def test_merged_purchase_must_fit_quantity_field() -> None:
    with pytest.raises(HTTPException) as error:
        reconcile_purchases(
            [], [buy("Рис", "99999999999.999"), buy("Рис", "0.001")], [], 1
        )
    assert error.value.status_code == 502


@pytest.mark.parametrize(
    ("name", "alias"),
    [
        ("Помидор", "Томаты"),
        ("Вешенки", "Грибы вешенки"),
        ("Масло сливочное", "сливочное масло"),
        ("Яйца куриные", "Яйцо"),
        ("Картофель", "Картошка"),
    ],
)
def test_food_aliases(name: str, alias: str) -> None:
    result = reconcile_purchases([], [buy(alias, "20")], [lot(1, name)], 1)
    assert [i.product_id for i in result] == [1]
