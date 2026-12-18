from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models import Deal, DealItem, Product, User
from backend.modules.deals.schemas import DealCreate, DealRead
from backend.modules.products.service import validate_piece_quantity


def validate_deal_product(product: Product, quantity: Decimal) -> None:
    """Проверяет возможность передачи продукта"""

    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    if product.expires_on is not None and product.expires_on < today:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Нельзя передать просроченный продукт",
        )
    validate_piece_quantity(product, quantity)
    if quantity > product.available_quantity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Недостаточно продукта «{product.name}»",
        )


def create_deal_item(product: Product, receiver_id: int, quantity: Decimal) -> DealItem:
    """Формирует позицию сделки"""

    return DealItem(
        product_id=product.id,
        sender_id=product.owner_id,
        receiver_id=receiver_id,
        product_name=product.name,
        quantity=quantity,
        unit=product.unit,
    )


async def get_user_deal(
    session: AsyncSession, user_id: int, deal_id: int, *, lock: bool = False
) -> Deal:
    """Получает сделку, доступную участнику"""

    statement = (
        select(Deal)
        .where(
            Deal.id == deal_id,
            or_(
                Deal.initiator_id == user_id,
                Deal.recipient_id == user_id,
            ),
        )
        .options(selectinload(Deal.items))
        .execution_options(populate_existing=True)
    )

    if lock:
        statement = statement.with_for_update()
    deal = await session.scalar(statement)
    if deal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Сделка не найдена",
        )
    return deal


async def create_deal(session: AsyncSession, user: User, data: DealCreate) -> DealRead:
    """Создаёт прямой запрос продукта у соседа"""

    if user.fridge_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Для обмена необходимо состоять в холодильнике",
        )
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    if data.due_date is not None and data.due_date < today:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Срок возврата не может быть в прошлом",
        )
    statement = (
        select(Product)
        .join(User, Product.owner_id == User.id)
        .where(
            Product.id == data.product_id,
            Product.owner_id != user.id,
            Product.visibility == "public",
            User.fridge_id == user.fridge_id,
        )
    )
    product = await session.scalar(statement)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Публичный продукт соседа не найден",
        )
    validate_deal_product(product, data.quantity)

    deal = Deal(
        fridge_id=user.fridge_id,
        initiator_id=user.id,
        recipient_id=product.owner_id,
        deal_type=data.deal_type,
        due_date=data.due_date,
        items=[],
    )
    deal.items.append(
        create_deal_item(
            product=product,
            receiver_id=user.id,
            quantity=data.quantity,
        )
    )
    if data.deal_type == "swap":
        if data.offered_product_id is None or data.offered_quantity is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Не указан встречный продукт",
            )
        offered_product = await session.scalar(
            select(Product).where(
                Product.id == data.offered_product_id,
                Product.owner_id == user.id,
            )
        )
        if offered_product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Встречный продукт не найден",
            )
        validate_deal_product(
            offered_product,
            data.offered_quantity,
        )
        deal.items.append(
            create_deal_item(
                product=offered_product,
                receiver_id=product.owner_id,
                quantity=data.offered_quantity,
            )
        )

    session.add(deal)
    await session.flush()
    result = DealRead.model_validate(deal)
    await session.commit()
    return result


async def get_deals(
    session: AsyncSession, user_id: int, limit: int = 50, offset: int = 0
) -> list[DealRead]:
    """Возвращает входящие и исходящие сделки пользователя"""

    statement = (
        select(Deal)
        .where(
            or_(
                Deal.initiator_id == user_id,
                Deal.recipient_id == user_id,
            )
        )
        .options(selectinload(Deal.items))
        .order_by(Deal.created_at.desc(), Deal.id.desc())
        .limit(limit)
        .offset(offset)
    )

    result = await session.scalars(statement)

    return [DealRead.model_validate(deal) for deal in result.all()]


async def get_locked_products(session: AsyncSession, deal: Deal) -> dict[int, Product]:
    """Блокирует партии сделки в порядке их идентификаторов"""

    ids = {item.product_id for item in deal.items}
    statement = (
        select(Product)
        .where(Product.id.in_(ids))
        .order_by(Product.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    result = await session.scalars(statement)
    products = {p.id: p for p in result}
    if not ids or len(products) != len(ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Продукты сделки недоступны",
        )
    return products


async def validate_deal_members(session: AsyncSession, deal: Deal) -> None:
    """Проверяет принадлежность участников холодильнику"""

    statement = (
        select(User.id)
        .where(
            User.id.in_([deal.initiator_id, deal.recipient_id]),
            User.fridge_id == deal.fridge_id,
        )
        .order_by(User.id)
        .with_for_update()
    )

    result = await session.scalars(statement)

    if len(result.all()) != 2:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Участники больше не состоят в одном холодильнике",
        )


async def commit_deal(session: AsyncSession, deal: Deal) -> DealRead:
    """Сохраняет изменения сделки и формирует ответ"""

    await session.flush()
    await session.refresh(
        deal,
        attribute_names=["updated_at"],
    )

    result = DealRead.model_validate(deal)
    await session.commit()
    return result


async def accept_deal(session: AsyncSession, user_id: int, deal_id: int) -> DealRead:
    """Принимает сделку и резервирует продукты"""

    deal = await get_user_deal(
        session,
        user_id,
        deal_id,
        lock=True,
    )

    if deal.recipient_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Принять сделку может только адресат",
        )
    if deal.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сделка уже обработана",
        )
    await validate_deal_members(session, deal)

    products = await get_locked_products(session, deal)
    for item in deal.items:
        product = products[item.product_id]
        if (
            product.owner_id != item.sender_id
            or product.name != item.product_name
            or product.unit != item.unit
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Данные продукта изменились",
            )
        if item.sender_id == deal.recipient_id and product.visibility != "public":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Запрашиваемый продукт больше не публичный",
            )
        validate_deal_product(product, item.quantity)

    for item in deal.items:
        products[item.product_id].reserved_quantity += item.quantity

    deal.status = "accepted"
    return await commit_deal(session, deal)


async def reject_deal(session: AsyncSession, user_id: int, deal_id: int) -> DealRead:
    """Отклоняет входящий запрос"""

    deal = await get_user_deal(
        session,
        user_id,
        deal_id,
        lock=True,
    )
    if deal.recipient_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Отклонить сделку может только адресат",
        )
    if deal.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сделка уже обработана",
        )
    deal.status = "rejected"
    return await commit_deal(session, deal)


async def cancel_deal(session: AsyncSession, user_id: int, deal_id: int) -> DealRead:
    """Отменяет сделку и освобождает зарезервированные продукты"""

    deal = await get_user_deal(
        session,
        user_id,
        deal_id,
        lock=True,
    )
    if deal.status not in {"pending", "accepted"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Эту сделку нельзя отменить",
        )
    if deal.status == "pending" and deal.initiator_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Отменить запрос может только инициатор",
        )
    if deal.initiator_confirmed or deal.recipient_confirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Передача уже подтверждена одной из сторон",
        )
    if deal.status == "accepted":
        products = await get_locked_products(session, deal)
        for item in deal.items:
            product = products[item.product_id]
            if (
                product.owner_id != item.sender_id
                or product.reserved_quantity < item.quantity
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Обнаружено несоответствие резерва",
                )
        for item in deal.items:
            products[item.product_id].reserved_quantity -= item.quantity
    deal.status = "cancelled"
    return await commit_deal(session, deal)
