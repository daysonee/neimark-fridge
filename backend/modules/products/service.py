from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Fridge, HistoryEvent, Product, User
from backend.modules.fridges.service import get_locked_user
from backend.modules.history.service import add_history_event
from backend.modules.products.schemas import (
    ProductAdjust,
    ProductConsume,
    ProductCreate,
    ProductRead,
    ProductUpdate,
)
from backend.modules.users.service import get_settings


def product_to_read(product: Product, owner: User) -> ProductRead:
    """Формирует карточку продукта для клиента"""
    return ProductRead.model_validate(
        {
            "id": product.id,
            "owner_id": product.owner_id,
            "owner_name": owner.name,
            "room": owner.room,
            "name": product.name,
            "category": product.category,
            "quantity": product.quantity,
            "reserved_quantity": product.reserved_quantity,
            "available_quantity": product.available_quantity,
            "unit": product.unit,
            "visibility": product.visibility,
            "expires_on": product.expires_on,
            "expiry_source": product.expiry_source,
            "barcode": product.barcode,
            "created_at": product.created_at,
            "updated_at": product.updated_at,
        }
    )


def validate_piece_quantity(product: Product, quantity: Decimal) -> None:
    """Проверяет целочисленность количества штучного продукта"""
    if product.unit == "pcs" and quantity != quantity.to_integral_value():
        raise HTTPException(
            status_code=422,
            detail="Количество штучного продукта должно быть целым",
        )


async def get_owned_product(
    session: AsyncSession,
    user_id: int,
    product_id: int,
    *,
    lock: bool = False,
) -> Product:
    """Возвращает продукт, принадлежащий пользователю"""
    statement = select(Product).where(
        Product.id == product_id,
        Product.owner_id == user_id,
    )

    if lock:
        statement = statement.with_for_update()
    product = await session.scalar(statement)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Продукт не найден"
        )

    return product


async def add_products_to_session(
    session: AsyncSession,
    user: User,
    items: list[ProductCreate],
) -> list[ProductRead]:
    """Создаёт продукты и историю в текущей транзакции"""

    user = await get_locked_user(session, user.id)
    settings = await get_settings(session, user.id)
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    products: list[Product] = []

    for item in items:
        visibility = item.visibility or settings.default_visibility
        expires_on = item.expires_on
        expiry_source = item.expiry_source
        if (
            "expires_on" not in item.model_fields_set
            and settings.default_expiry_days is not None
        ):
            expires_on = today + timedelta(days=settings.default_expiry_days)
            expiry_source = "estimated"

        if user.fridge_id is None:
            visibility = "private"

        product = Product(
            owner_id=user.id,
            name=item.name,
            quantity=item.quantity,
            reserved_quantity=Decimal("0"),
            unit=item.unit,
            category=item.category,
            visibility=visibility,
            expires_on=expires_on,
            expiry_source=expiry_source,
            barcode=item.barcode,
        )

        session.add(product)
        products.append(product)

    await session.flush()

    for product in products:
        add_history_event(
            session=session,
            product=product,
            actor_id=user.id,
            event_type="added",
            quantity_before=Decimal("0"),
        )

    return [product_to_read(product, user) for product in products]


async def create_products(
    session: AsyncSession,
    user: User,
    items: list[ProductCreate],
) -> list[ProductRead]:
    """Создаёт продукты и сохраняет изменения"""

    result = await add_products_to_session(
        session,
        user,
        items,
    )

    await session.commit()
    return result


async def is_creator(session: AsyncSession, user: User) -> bool:
    if user.fridge_id is None:
        return False
    return (
        await session.scalar(
            select(Fridge.id)
            .join(User, User.fridge_id == Fridge.id)
            .where(
                Fridge.id == user.fridge_id,
                Fridge.creator_id == user.id,
                User.id == user.id,
            )
        )
        is not None
    )


async def editable_product(
    session: AsyncSession, user: User, product_id: int
) -> tuple[Product, User]:
    """Блокирует партию и проверяет членство обеих сторон перед правкой."""
    if not await is_creator(session, user):
        return await get_owned_product(session, user.id, product_id, lock=True), user

    fridge_id = user.fridge_id
    actor = await get_locked_user(session, user.id)
    if actor.fridge_id != fridge_id:
        raise HTTPException(status_code=403, detail="Вы вышли из блока")
    result = await session.execute(
        select(Product, User)
        .join(User, Product.owner_id == User.id)
        .where(Product.id == product_id, User.fridge_id == fridge_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Продукт не найден")
    return row[0], row[1]


async def get_products(
    session: AsyncSession,
    user: User,
    scope: Literal["mine", "block", "admin"] = "mine",
    search: str | None = None,
    category: str | None = None,
    limit: int | None = 50,
    offset: int = 0,
) -> list[ProductRead]:
    """Возвращает доступные пользователю активные продукты"""
    statement = (
        select(Product, User)
        .join(User, Product.owner_id == User.id)
        .where(Product.quantity > 0)
    )

    if scope == "mine":
        statement = statement.where(Product.owner_id == user.id)
    else:
        if user.fridge_id is None:
            raise HTTPException(
                status_code=400, detail="Пользователь не состоит в холодильнике"
            )
        statement = statement.where(User.fridge_id == user.fridge_id)
        if scope == "admin":
            if not await is_creator(session, user):
                raise HTTPException(
                    status_code=403, detail="Только для создателя блока"
                )
        else:
            statement = statement.where(Product.visibility == "public")
    if search:
        statement = statement.where(Product.name.icontains(search, autoescape=True))
    if category:
        statement = statement.where(Product.category == category)
    statement = (
        statement.order_by(
            Product.expires_on.asc().nulls_last(),
            Product.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )

    result = await session.execute(statement)
    return [product_to_read(product, owner) for product, owner in result.all()]


async def get_product(
    session: AsyncSession,
    user: User,
    product_id: int,
) -> ProductRead:
    """Возвращает карточку продукта с проверкой доступа"""
    statement = (
        select(Product, User)
        .join(User, Product.owner_id == User.id)
        .where(Product.id == product_id)
    )

    if user.fridge_id is None:
        statement = statement.where(Product.owner_id == user.id)
    else:
        shared = and_(User.fridge_id == user.fridge_id, Product.quantity > 0)
        if not await is_creator(session, user):
            shared = and_(shared, Product.visibility == "public")
        statement = statement.where(or_(Product.owner_id == user.id, shared))

    result = await session.execute(statement)
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Продукт не найден")

    product, owner = row
    return product_to_read(product, owner)


async def update_product(
    session: AsyncSession,
    user: User,
    product_id: int,
    data: ProductUpdate,
) -> ProductRead:
    """Обновляет разрешённые поля карточки продукта."""
    user = await get_locked_user(session, user.id)
    product, owner = await editable_product(session, user, product_id)
    changes = data.model_dump(exclude_unset=True)

    if changes.get("visibility") == "public" and user.fridge_id is None:
        raise HTTPException(
            status_code=400,
            detail="Публичные продукты доступны только участникам блока",
        )

    for field, value in changes.items():
        setattr(product, field, value)

    if "expires_on" in changes:
        product.expiry_source = "user" if product.expires_on is not None else "none"

    add_history_event(
        session=session,
        product=product,
        actor_id=user.id,
        event_type="updated",
        quantity_before=product.quantity,
    )

    await session.flush()
    await session.refresh(product)
    result = product_to_read(product, owner)
    await session.commit()

    return result


async def consume_product(
    session: AsyncSession,
    user: User,
    product_id: int,
    data: ProductConsume,
    operation_id: UUID,
) -> ProductRead:
    """Списывает продукт и возвращает текущий остаток при повторе операции"""
    product, owner = await editable_product(session, user, product_id)

    statement = select(HistoryEvent).where(
        HistoryEvent.user_id == owner.id,
        HistoryEvent.product_id == product.id,
        HistoryEvent.operation_id == operation_id,
    )
    previous = await session.scalar(statement)
    if previous is not None:
        if (
            previous.actor_id != user.id
            or previous.operation_mode != data.mode
            or previous.event_type != data.reason
            or previous.comment != data.comment
            or (data.mode == "partial" and data.quantity != -previous.quantity_delta)
        ):
            raise HTTPException(
                status_code=409,
                detail="Ключ списания уже использован с другими параметрами",
            )
        return product_to_read(product, owner)

    if product.quantity == 0:
        raise HTTPException(status_code=409, detail="Продукт уже списан")
    if product.available_quantity <= 0:
        raise HTTPException(status_code=409, detail="Весь остаток в резерве по сделкам")
    if data.mode == "full":
        quantity = product.available_quantity
    else:
        if data.quantity is None:
            raise HTTPException(status_code=422, detail="Необходимо указать количество")
        quantity = data.quantity
    validate_piece_quantity(product, quantity)
    if quantity > product.available_quantity:
        raise HTTPException(
            status_code=409, detail="Недостаточно доступного количества продукта"
        )
    quantity_before = product.quantity
    product.quantity -= quantity
    add_history_event(
        session=session,
        product=product,
        actor_id=user.id,
        event_type=data.reason,
        quantity_before=quantity_before,
        comment=data.comment,
        operation_id=operation_id,
        operation_mode=data.mode,
    )
    await session.flush()
    await session.refresh(product)
    result = product_to_read(product, owner)
    await session.commit()
    return result


async def adjust_product(
    session: AsyncSession, user: User, product_id: int, data: ProductAdjust
) -> ProductRead:
    """Устанавливает фактический остаток продукта"""
    product, owner = await editable_product(session, user, product_id)
    quantity = data.remaining_quantity
    validate_piece_quantity(product, quantity)
    if quantity < product.reserved_quantity:
        raise HTTPException(
            status_code=409, detail="Остаток не может быть меньше резерва"
        )
    if quantity == product.quantity:
        raise HTTPException(status_code=400, detail="Количество не изменилось")
    quantity_before = product.quantity
    product.quantity = quantity

    add_history_event(
        session=session,
        product=product,
        actor_id=user.id,
        event_type="correction",
        quantity_before=quantity_before,
        comment=data.comment,
    )
    await session.flush()
    await session.refresh(product)
    result = product_to_read(product, owner)
    await session.commit()
    return result
