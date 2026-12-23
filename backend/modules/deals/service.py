from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models import Deal, DealItem, Debt, Product, User
from backend.modules.deals.schemas import DealCreate, DealRead
from backend.modules.fridges.service import lock_fridge
from backend.modules.history.service import add_history_event
from backend.modules.notifications.service import notify_user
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
    fridge_id = user.fridge_id
    await lock_fridge(session, fridge_id)
    await session.refresh(user)
    if user.fridge_id != fridge_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Принадлежность холодильнику изменилась",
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
    await notify_user(
        session,
        deal.recipient_id,
        "deal.requested",
        deal.id,
        f"У вас запрос на продукт «{product.name}». Сделка №{deal.id}.",
    )
    result = DealRead.model_validate(deal)
    await session.commit()
    return result


async def get_deals(
    session: AsyncSession,
    user_id: int,
    limit: int = 50,
    offset: int = 0,
    *,
    active_only: bool = False,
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

    if active_only:
        statement = statement.where(Deal.status.in_(["pending", "accepted"]))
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
        .with_for_update(key_share=True)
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
    await notify_user(
        session,
        deal.initiator_id,
        "deal.accepted",
        deal.id,
        f"Ваш запрос по сделке №{deal.id} принят. Продукты зарезервированы.",
    )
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
    await notify_user(
        session,
        deal.initiator_id,
        "deal.rejected",
        deal.id,
        f"Ваш запрос по сделке №{deal.id} отклонён.",
    )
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
    recipient_id = (
        deal.recipient_id if user_id == deal.initiator_id else deal.initiator_id
    )
    await notify_user(
        session,
        recipient_id,
        "deal.cancelled",
        deal.id,
        f"Сделка №{deal.id} отменена другим участником.",
    )
    return await commit_deal(session, deal)


def validate_reserved_products(deal: Deal, products: dict[int, Product]) -> None:
    """Проверяет зарезервированные продукты перед передачей"""

    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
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
        if product.reserved_quantity < item.quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Недостаточный резерв продукта",
            )
        if product.quantity < item.quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Недостаточное количество продукта",
            )
        if product.expires_on is not None and product.expires_on < today:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Истёк срок годности продукта «{product.name}»",
            )


async def transfer_product(
    session: AsyncSession,
    deal: Deal,
    item: DealItem,
    product: Product,
    actor_id: int,
) -> None:
    """Передаёт продукт и записывает историю обеих сторон"""

    quantity_before = product.quantity
    product.quantity -= item.quantity
    product.reserved_quantity -= item.quantity
    received_product = Product(
        owner_id=item.receiver_id,
        name=product.name,
        category=product.category,
        quantity=item.quantity,
        reserved_quantity=Decimal("0"),
        unit=product.unit,
        visibility="private",
        expires_on=product.expires_on,
        expiry_source=product.expiry_source,
        barcode=product.barcode,
    )
    session.add(received_product)
    await session.flush()
    add_history_event(
        session=session,
        product=product,
        actor_id=actor_id,
        event_type="transfer_out",
        quantity_before=quantity_before,
        counterparty_id=item.receiver_id,
        comment=f"Передача по сделке №{deal.id} ({deal.deal_type})",
    )
    add_history_event(
        session=session,
        product=received_product,
        actor_id=actor_id,
        event_type="transfer_in",
        quantity_before=Decimal("0"),
        counterparty_id=item.sender_id,
        comment=f"Получение по сделке №{deal.id} ({deal.deal_type})",
    )


def create_debt(session: AsyncSession, deal: Deal, item: DealItem) -> None:
    """Создаёт задолженность по завершённому одалживанию"""

    debt = Debt(
        deal_item_id=item.id,
        fridge_id=deal.fridge_id,
        creditor_id=item.sender_id,
        debtor_id=item.receiver_id,
        product_name=item.product_name,
        unit=item.unit,
        original_quantity=item.quantity,
        remaining_quantity=item.quantity,
        status="active",
        due_date=deal.due_date,
    )
    session.add(debt)


async def confirm_deal(session: AsyncSession, user_id: int, deal_id: int) -> DealRead:
    """Подтверждает физическую передачу продуктов"""

    deal = await get_user_deal(
        session,
        user_id,
        deal_id,
        lock=True,
    )

    if deal.status == "completed":
        return DealRead.model_validate(deal)
    if deal.status != "accepted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Подтвердить можно только принятую сделку",
        )
    await validate_deal_members(session, deal)
    products = await get_locked_products(session, deal)
    validate_reserved_products(deal, products)
    if user_id == deal.initiator_id:
        if deal.initiator_confirmed:
            return DealRead.model_validate(deal)
        deal.initiator_confirmed = True
    else:
        if deal.recipient_confirmed:
            return DealRead.model_validate(deal)
        deal.recipient_confirmed = True
    if not (deal.initiator_confirmed and deal.recipient_confirmed):
        return await commit_deal(session, deal)
    for item in deal.items:
        product = products[item.product_id]
        await transfer_product(
            session=session,
            deal=deal,
            item=item,
            product=product,
            actor_id=user_id,
        )
        if deal.deal_type == "loan":
            create_debt(
                session=session,
                deal=deal,
                item=item,
            )
    deal.status = "completed"
    deal.completed_at = datetime.now(UTC)
    for participant_id in (deal.initiator_id, deal.recipient_id):
        await notify_user(
            session,
            participant_id,
            "deal.completed",
            deal.id,
            f"Сделка №{deal.id} завершена. Запасы продуктов обновлены.",
        )
    return await commit_deal(session, deal)


async def withdraw_confirmation(
    session: AsyncSession, user_id: int, deal_id: int
) -> DealRead:
    """Отзывает своё подтверждение до завершения передачи"""

    deal = await get_user_deal(
        session,
        user_id,
        deal_id,
        lock=True,
    )
    if deal.status != "accepted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Отозвать подтверждение можно только в принятой сделке",
        )
    if user_id == deal.initiator_id:
        deal.initiator_confirmed = False
    else:
        deal.recipient_confirmed = False
    return await commit_deal(session, deal)
