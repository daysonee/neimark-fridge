import json
from datetime import UTC, datetime
from decimal import Decimal
from html.parser import HTMLParser
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.database import get_session
from backend.core.dependencies import get_current_user
from backend.models import Product, User
from frontend import router

QUICK = "/app/partials/products/1/quick-consume"
ACTIONS = {
    QUICK,
    "/app/partials/products/1/consume-partial",
    "/app/partials/products/2/consume-partial",
    "/app/partials/products/2/consume-full",
    "/app/partials/debts/1/return-request",
    "/app/partials/debts/2/direct-return",
    "/app/partials/recipes/1/cook",
}


class Actions(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.keys: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        path = attributes.get("hx-post")
        if path in ACTIONS:
            values = json.loads(attributes.get("hx-vals") or "{}")
            if "operation_id" in values:
                self.keys[path] = values["operation_id"]


def render_actions() -> dict[str, str]:
    parser = Actions()
    for page in ("fridge", "exchange", "recipes"):
        template = router.templates.get_template(f"partials/{page}.html")
        parser.feed(
            template.render(
                user=User(id=1),
                fridge={"id": 1},
                scope="mine",
                tab="debts",
                unit_labels=router.UNIT_LABELS,
                settings={},
                pending_returns={},
                products=[
                    dict(
                        id=i,
                        owner_id=1,
                        unit=unit,
                        quantity=Decimal(5),
                        reserved_quantity=Decimal(0),
                        available_quantity=Decimal(5),
                    )
                    for i, unit in enumerate(("pcs", "g"), start=1)
                ],
                debts=[
                    dict(
                        id=i,
                        debtor_id=i,
                        status="active",
                        remaining_quantity=Decimal(1),
                        original_quantity=Decimal(1),
                        unit="pcs",
                    )
                    for i in (1, 2)
                ],
                saved_recipes=[{"id": 1}],
            )
        )
    return parser.keys


def test_each_action_gets_a_new_uuid_on_render() -> None:
    first, second = render_actions(), render_actions()
    assert first.keys() == second.keys() == ACTIONS
    assert len({UUID(k) for k in (*first.values(), *second.values())}) == 2 * len(
        ACTIONS
    )


@pytest.fixture
def api() -> tuple[TestClient, AsyncMock]:
    app = FastAPI()
    app.include_router(router.router)
    session = AsyncMock(spec=AsyncSession)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: User(id=1, name="Егор")
    return TestClient(app), session


@pytest.mark.parametrize("path", sorted(ACTIONS))
def test_requires_operation_uuid(api: tuple[TestClient, AsyncMock], path: str) -> None:
    client, session = api
    for extra in ({}, {"operation_id": "invalid"}):
        response = client.post(path, data={"quantity": "1", **extra})
        assert response.status_code == 422
    session.add.assert_not_called()


def test_retry_and_new_consumption(
    api: tuple[TestClient, AsyncMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, session = api
    monkeypatch.setattr(
        router, "_render_fridge_page", AsyncMock(return_value=HTMLResponse())
    )
    now = datetime.now(UTC)
    product = Product(
        id=1,
        owner_id=1,
        name="Яйца",
        quantity=Decimal(5),
        reserved_quantity=Decimal(0),
        unit="pcs",
        visibility="private",
        expiry_source="none",
        created_at=now,
        updated_at=now,
    )
    first = render_actions()[QUICK]
    session.scalar.side_effect = [product, None]
    assert client.post(QUICK, data={"operation_id": first}).status_code == 200
    event = session.add.call_args.args[0]
    assert event.operation_id == UUID(first)

    session.scalar.side_effect = [product, event]
    assert client.post(QUICK, data={"operation_id": first}).status_code == 200
    session.add.assert_called_once()
    assert product.quantity == 4

    second = render_actions()[QUICK]
    session.scalar.side_effect = [product, None]
    assert client.post(QUICK, data={"operation_id": second}).status_code == 200
    assert session.add.call_count == 2
    assert session.add.call_args.args[0].operation_id == UUID(second)
    assert product.quantity == 3
