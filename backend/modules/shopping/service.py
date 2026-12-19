from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import ShoppingItem, User
from backend.modules.products.schemas import ProductCreate, ProductRead
from backend.modules.products.service import add_products_to_session
from backend.modules.shopping.schemas import (
    ShoppingItemCreate,
    ShoppingItemRead,
    ShoppingItemUpdate,
    ShoppingTransferRequest,
)


async def get_owned_shopping_item(
    session: AsyncSession, user_id: int, item_id: int
) -> ShoppingItem:
    """Получает и блокирует собственную позицию покупок"""

    statement = (
        select(ShoppingItem)
        .where(
            ShoppingItem.id == item_id,
            ShoppingItem.user_id == user_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    item = await session.scalar(statement)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Позиция списка покупок не найдена",
        )
    return item


async def create_shopping_item(
    session: AsyncSession, user_id: int, data: ShoppingItemCreate
) -> ShoppingItemRead:
    """Добавляет позицию в список покупок"""

    item = ShoppingItem(
        user_id=user_id,
        name=data.name,
        quantity=data.quantity,
        unit=data.unit,
        category=data.category,
        source=data.source,
    )
    session.add(item)
    await session.flush()
    result = ShoppingItemRead.model_validate(item)
    await session.commit()
    return result


async def get_shopping_items(
    session: AsyncSession,
    user_id: int,
    purchased: bool | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[ShoppingItemRead]:
    """Возвращает персональный список покупок"""

    statement = select(ShoppingItem).where(ShoppingItem.user_id == user_id)
    if purchased is not None:
        statement = statement.where(ShoppingItem.purchased == purchased)
    statement = (
        statement.order_by(
            ShoppingItem.purchased.asc(),
            ShoppingItem.created_at.desc(),
            ShoppingItem.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    result = await session.scalars(statement)
    return [ShoppingItemRead.model_validate(item) for item in result.all()]


async def update_shopping_item(
    session: AsyncSession,
    user_id: int,
    item_id: int,
    data: ShoppingItemUpdate,
) -> ShoppingItemRead:
    """Изменяет количество или отметку покупки"""

    item = await get_owned_shopping_item(
        session,
        user_id,
        item_id,
    )

    if data.quantity is not None:
        if item.unit == "pcs" and data.quantity != data.quantity.to_integral_value():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Количество штучного продукта должно быть целым",
            )
        item.quantity = data.quantity
    if data.purchased is not None:
        item.purchased = data.purchased

    await session.flush()
    await session.refresh(item)
    result = ShoppingItemRead.model_validate(item)
    await session.commit()
    return result


async def delete_shopping_item(
    session: AsyncSession, user_id: int, item_id: int
) -> None:
    """Удаляет позицию из списка покупок"""

    item = await get_owned_shopping_item(
        session,
        user_id,
        item_id,
    )
    await session.delete(item)
    await session.commit()


async def transfer_shopping_items(
    session: AsyncSession,
    user: User,
    data: ShoppingTransferRequest,
) -> list[ProductRead]:
    """Переносит подтверждённые покупки в запасы пользователя"""

    requested = {item.item_id: item for item in data.items}

    statement = (
        select(ShoppingItem)
        .where(
            ShoppingItem.user_id == user.id,
            ShoppingItem.id.in_(requested.keys()),
        )
        .order_by(ShoppingItem.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    result = await session.scalars(statement)
    items = list(result.all())

    if len(items) != len(requested):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Одна из позиций списка покупок не найдена",
        )
    products: list[ProductCreate] = []

    for item in items:
        transfer = requested[item.id]
        if not item.purchased:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Продукт «{item.name}» ещё не куплен",
            )
        if (
            item.unit == "pcs"
            and transfer.quantity != transfer.quantity.to_integral_value()
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Количество штучного продукта должно быть целым",
            )
        products.append(
            ProductCreate.model_validate(
                {
                    "name": item.name,
                    "quantity": transfer.quantity,
                    "unit": item.unit,
                    "category": item.category,
                    **transfer.model_dump(
                        include={"expires_on", "visibility"}, exclude_unset=True
                    ),
                }
            )
        )
    created_products = await add_products_to_session(session, user, products)
    for item in items:
        await session.delete(item)
    await session.commit()
    return created_products
