from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.modules.products.schemas import ProductCreate


def test_full_product() -> None:
    data = {
        "name": "Молоко",
        "quantity": "750.5",
        "unit": "ml",
        "category": "dairy",
        "expires_on": "2026-12-25",
        "visibility": "private",
        "expiry_source": "user",
        "barcode": None,
    }

    product = ProductCreate.model_validate(data)

    assert product.quantity == Decimal("750.5")
    assert product.expires_on == date(2026, 12, 25)
    assert product.model_dump(mode="json") == data


@pytest.mark.parametrize(("unit", "quantity"), [("g", "1.25"), ("pcs", "2")])
def test_required_fields_only(unit: str, quantity: str) -> None:
    product = ProductCreate.model_validate(
        {"name": "Сыр", "quantity": quantity, "unit": unit}
    )

    assert product.quantity == Decimal(quantity)
    assert product.category is None
    assert product.expires_on is None
    assert product.visibility is None


@pytest.mark.parametrize("field", ["name", "quantity", "unit"])
def test_missing_field(field: str) -> None:
    data = {"name": "Сыр", "quantity": "100", "unit": "g"}
    del data[field]

    with pytest.raises(ValidationError) as exc:
        ProductCreate.model_validate(data)

    assert exc.value.errors()[0]["loc"] == (field,)
    assert exc.value.errors()[0]["type"] == "missing"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", ""),
        ("name", "a" * 101),
        ("quantity", "0"),
        ("quantity", "-1"),
        ("quantity", "abc"),
        ("unit", "km"),
        ("category", "a" * 51),
        ("expires_on", "2026-02-30"),
        ("visibility", "unknown"),
    ],
)
def test_invalid_field(field: str, value: str) -> None:
    data = {"name": "Сыр", "quantity": "100", "unit": "g"}
    data[field] = value

    with pytest.raises(ValidationError) as exc:
        ProductCreate.model_validate(data)

    assert any(error["loc"] == (field,) for error in exc.value.errors())


def test_blank_name() -> None:
    with pytest.raises(ValidationError):
        ProductCreate.model_validate({"name": "   ", "quantity": "1", "unit": "g"})


def test_fractional_pieces() -> None:
    with pytest.raises(ValidationError):
        ProductCreate.model_validate({"name": "Яйца", "quantity": "2.5", "unit": "pcs"})


def test_strip_product_name() -> None:
    product = ProductCreate.model_validate(
        {"name": "  Молоко  ", "quantity": "500", "unit": "ml"}
    )

    assert product.name == "Молоко"


def test_whole_decimal_pieces() -> None:
    product = ProductCreate.model_validate(
        {"name": "Яйца", "quantity": "2.0", "unit": "pcs"}
    )

    assert product.quantity == Decimal("2")
