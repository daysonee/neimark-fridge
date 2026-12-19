import httpx
from fastapi import HTTPException, status
from pydantic import TypeAdapter, ValidationError

from backend.modules.barcodes.schemas import (
    BarcodeDraft,
    ExternalProduct,
    ExternalResponse,
)
from backend.modules.products.schemas import PositiveQuantity, Unit

BASE_URL = "https://world.openfoodfacts.org/api/v2/product"

HEADERS = {
    "User-Agent": ("NeimarkFridge/0.1 (https://github.com/daysonee/neimark-fridge)"),
}

FIELDS = (
    "product_name_ru,product_name,brands,"
    "product_quantity,product_quantity_unit,"
    "categories_tags_ru"
)

QUANTITY_ADAPTER = TypeAdapter(PositiveQuantity)


def valid_checksum(code: str) -> bool:
    """Проверяет формат и контрольную цифру GTIN"""

    if len(code) not in (8, 12, 13, 14) or not code.isascii() or not code.isdigit():
        return False
    total = sum(
        int(digit) * (3 if index % 2 == 0 else 1)
        for index, digit in enumerate(reversed(code[:-1]))
    )

    return (total + int(code[-1])) % 10 == 0


def make_draft(code: str, product: ExternalProduct) -> BarcodeDraft:
    """Преобразует внешний продукт в черновик карточки"""

    name = (product.product_name_ru or "").strip() or (
        product.product_name or ""
    ).strip()

    category = next(
        (
            tag
            for tag in reversed(product.categories_tags_ru or [])
            if ":" not in tag and 0 < len(tag) <= 50
        ),
        None,
    )

    unit: Unit | None = None
    raw_unit = product.product_quantity_unit
    quantity = None

    if raw_unit in ("g", "ml"):
        try:
            quantity = QUANTITY_ADAPTER.validate_python(product.product_quantity)
            unit = "g" if raw_unit == "g" else "ml"
        except ValidationError:
            quantity = None

    draft = BarcodeDraft(
        barcode=code,
        name=name if 0 < len(name) <= 100 else None,
        brand=product.brands,
        category=category,
        quantity=quantity,
        unit=unit,
    )
    if not draft.name:
        draft.warnings.append("Укажите название продукта")
    if quantity is None:
        draft.warnings.append("Уточните количество и единицу измерения")
    return draft


async def lookup_barcode(code: str) -> BarcodeDraft:
    """Ищет продукт по штрихкоду в Open Food Facts"""

    if not valid_checksum(code):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Некорректный штрихкод",
        )

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"{BASE_URL}/{code}",
                headers=HEADERS,
                params={"fields": FIELDS},
            )

        if response.status_code == 404:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Товар не найден. Добавьте его вручную",
            )
        if response.status_code == 429:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Лимит запросов Open Food Facts исчерпан",
            )
        response.raise_for_status()
        result = ExternalResponse.model_validate_json(response.content)

    except httpx.TimeoutException as error:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Open Food Facts не ответил вовремя",
        ) from error
    except (httpx.HTTPError, ValidationError) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Ошибка ответа Open Food Facts",
        ) from error

    if result.status == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Товар не найден. Добавьте его вручную",
        )
    if result.product is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Нет данных товара в ответе Open Food Facts",
        )
    return make_draft(code, result.product)
