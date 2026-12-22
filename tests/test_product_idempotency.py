from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.database import get_session
from backend.core.dependencies import get_current_user
from backend.models import Product, User
from backend.modules.products.router import router

PATH = "/products/1/consume"


@pytest.fixture
def api() -> Iterator[tuple[TestClient, AsyncMock]]:
    """Подменяет сессию и авторизацию для проверки маршрута списания"""
    app = FastAPI()
    app.include_router(router)
    session = AsyncMock(spec=AsyncSession)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: User(id=1, name="Егор")
    with TestClient(app) as client:
        yield client, session


def test_required_key(api: tuple[TestClient, AsyncMock]) -> None:
    """Отклоняет запросы без UUID до обращения к базе"""
    client, session = api
    for headers in ({}, {"Idempotency-Key": "invalid"}):
        response = client.post(PATH, json={"mode": "full"}, headers=headers)
        assert response.status_code == 422
    session.scalar.assert_not_awaited()


@pytest.mark.parametrize("mode, remaining", [("partial", 800), ("full", 0)])
def test_repeat_consumption(
    api: tuple[TestClient, AsyncMock], mode: str, remaining: int
) -> None:
    """Проверяет повтор списания и конфликт при изменении параметров"""
    client, session = api
    now = datetime.now(UTC)
    product = Product(
        id=1,
        owner_id=1,
        name="Молоко",
        quantity=Decimal(1000),
        reserved_quantity=Decimal(0),
        unit="ml",
        visibility="private",
        expiry_source="none",
        created_at=now,
        updated_at=now,
    )
    headers = {"Idempotency-Key": str(uuid4())}
    body = {"mode": mode}
    if mode == "partial":
        body["quantity"] = "200"
    session.scalar.side_effect = [product, None]
    first = client.post(PATH, headers=headers, json=body)
    assert first.status_code == 200
    event = session.add.call_args.args[0]
    assert event.operation_id == UUID(headers["Idempotency-Key"])
    assert event.operation_mode == mode

    session.scalar.side_effect = [product, event]
    repeat = client.post(PATH, headers=headers, json=body)
    assert repeat.status_code == 200
    assert Decimal(repeat.json()["quantity"]) == remaining

    conflicts = [dict(body, reason="discarded"), dict(body, comment="Другой")]
    if mode == "partial":
        conflicts.extend([dict(body, quantity="300"), {"mode": "full"}])
    for changed in conflicts:
        session.scalar.side_effect = [product, event]
        assert client.post(PATH, headers=headers, json=changed).status_code == 409
    session.add.assert_called_once()
    session.commit.assert_awaited_once()


@pytest.mark.parametrize("reserve, status", [(1, 200), (100, 409)])
def test_full_consume_respects_reserve(
    api: tuple[TestClient, AsyncMock], reserve: int, status: int
) -> None:
    client, session = api
    now = datetime.now(UTC)
    product = Product(
        id=1, owner_id=1, name="Мука", quantity=Decimal(100),
        reserved_quantity=Decimal(reserve), unit="g", visibility="public",
        expiry_source="none", created_at=now, updated_at=now,
    )
    session.scalar.side_effect = [product, None]
    res = client.post(
        PATH, headers={"Idempotency-Key": str(uuid4())}, json={"mode": "full"}
    )
    assert res.status_code == status
    assert product.quantity == product.reserved_quantity == reserve
    if status == 200:
        assert session.add.call_args.args[0].quantity_delta == -99
    else:
        session.add.assert_not_called()
        session.commit.assert_not_awaited()
