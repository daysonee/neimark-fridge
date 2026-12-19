from typing import Annotated

from fastapi import APIRouter, Query, status

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.products.schemas import ProductRead
from backend.modules.shopping.schemas import (
    ShoppingItemCreate,
    ShoppingItemRead,
    ShoppingItemUpdate,
    ShoppingTransferRequest,
)
from backend.modules.shopping.service import (
    create_shopping_item,
    delete_shopping_item,
    get_shopping_items,
    transfer_shopping_items,
    update_shopping_item,
)

router = APIRouter(
    prefix="/shopping",
    tags=["Shopping"],
)


@router.post("/items", status_code=status.HTTP_201_CREATED)
async def add_shopping_item(
    data: ShoppingItemCreate,
    user: CurrentUser,
    session: SessionDep,
) -> ShoppingItemRead:
    """Добавляет позицию в список покупок"""

    return await create_shopping_item(
        session,
        user.id,
        data,
    )


@router.get("/items")
async def list_shopping_items(
    user: CurrentUser,
    session: SessionDep,
    purchased: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ShoppingItemRead]:
    """Возвращает список покупок"""

    return await get_shopping_items(
        session,
        user.id,
        purchased,
        limit,
        offset,
    )


@router.patch("/items/{item_id}")
async def edit_shopping_item(
    item_id: int,
    data: ShoppingItemUpdate,
    user: CurrentUser,
    session: SessionDep,
) -> ShoppingItemRead:
    """Изменяет позицию списка покупок"""

    return await update_shopping_item(
        session,
        user.id,
        item_id,
        data,
    )


@router.delete(
    "/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_shopping_item(
    item_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> None:
    """Удаляет позицию списка покупок"""

    await delete_shopping_item(
        session,
        user.id,
        item_id,
    )


@router.post("/transfer")
async def transfer_purchases(
    data: ShoppingTransferRequest,
    user: CurrentUser,
    session: SessionDep,
) -> list[ProductRead]:
    """Переносит покупки в холодильник"""

    return await transfer_shopping_items(
        session,
        user,
        data,
    )
