from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, status

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.history.schemas import HistoryRead
from backend.modules.history.service import get_history
from backend.modules.products import service
from backend.modules.products.schemas import (
    ProductAdjust,
    ProductBatchCreate,
    ProductConsume,
    ProductCreate,
    ProductRead,
    ProductUpdate,
)

router = APIRouter(prefix="/products", tags=["Products"])


@router.get("")
async def list_products(
    session: SessionDep,
    user: CurrentUser,
    scope: Literal["mine", "block", "admin"] = "mine",
    search: str | None = None,
    category: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ProductRead]:
    """Возвращает список доступных продуктов"""
    return await service.get_products(
        session, user, scope, search, category, limit, offset
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_product(
    data: ProductCreate,
    session: SessionDep,
    user: CurrentUser,
) -> ProductRead:
    """Добавляет продукт"""
    products = await service.create_products(session, user, [data])
    return products[0]


@router.post("/batch", status_code=status.HTTP_201_CREATED)
async def create_product_batch(
    data: ProductBatchCreate,
    session: SessionDep,
    user: CurrentUser,
) -> list[ProductRead]:
    """Добавляет несколько продуктов одной транзакцией"""
    return await service.create_products(session, user, data.items)


@router.get("/{product_id}")
async def get_product(
    product_id: int,
    session: SessionDep,
    user: CurrentUser,
) -> ProductRead:
    """Возвращает карточку продукта"""
    return await service.get_product(session, user, product_id)


@router.patch("/{product_id}")
async def update_product(
    product_id: int,
    data: ProductUpdate,
    session: SessionDep,
    user: CurrentUser,
) -> ProductRead:
    """Редактирует карточку продукта"""
    return await service.update_product(session, user, product_id, data)


@router.post("/{product_id}/consume")
async def consume_product(
    product_id: int,
    data: ProductConsume,
    session: SessionDep,
    user: CurrentUser,
    operation_id: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> ProductRead:
    """Списывает продукт один раз для каждого ключа операции в пределах партии"""
    return await service.consume_product(session, user, product_id, data, operation_id)


@router.post("/{product_id}/adjust")
async def adjust_product(
    product_id: int,
    data: ProductAdjust,
    session: SessionDep,
    user: CurrentUser,
) -> ProductRead:
    """Корректирует остаток продукта"""
    return await service.adjust_product(session, user, product_id, data)


@router.get("/{product_id}/history")
async def get_product_history(
    product_id: int,
    session: SessionDep,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[HistoryRead]:
    """Возвращает историю конкретной партии продукта"""
    await service.get_owned_product(session, user.id, product_id)
    events = await get_history(
        session,
        user.id,
        product_id=product_id,
        limit=limit,
        offset=offset,
    )
    return [HistoryRead.model_validate(event) for event in events]
