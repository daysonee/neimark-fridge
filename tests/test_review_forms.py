from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.database import get_session
from backend.core.dependencies import get_current_user
from backend.main import app
from backend.models import User
from backend.modules.deals import service as deals
from backend.modules.debts import service as debts
from backend.modules.fridges import service as fridges
from backend.modules.presets import service as presets
from backend.modules.recipes import service as recipes
from backend.modules.recipes import storage
from backend.modules.shopping import service as shopping


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    user = User(id=1, name="Аня", fridge_id=3)
    session = AsyncMock(spec=AsyncSession)
    session.get.return_value = None
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)
    monkeypatch.setattr(
        fridges,
        "get_current_fridge",
        AsyncMock(return_value=SimpleNamespace(name="Дом", creator_id=2)),
    )
    monkeypatch.setattr(presets, "get_presets", AsyncMock(return_value=[]))
    monkeypatch.setattr(deals, "get_deals", AsyncMock(return_value=[]))
    monkeypatch.setattr(debts, "get_debts", AsyncMock(return_value=[]))
    return TestClient(app)


def test_recipe_options_after_generation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    generate = AsyncMock(side_effect=HTTPException(422, "Повторите"))
    monkeypatch.setattr(recipes, "generate_recipe", generate)
    monkeypatch.setattr(storage, "get_saved_recipes", AsyncMock(return_value=[]))
    flags = {"allow_neighbor_products": "true", "allow_extra_purchases": "true"}
    result = client.post("/app/partials/recipes/generate", data=flags)
    assert generate.await_args
    for name in flags:
        assert getattr(generate.await_args.args[2], name)
        assert f'name="{name}" value="true" checked' in result.text


def test_transfer_displayed_items(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [
        SimpleNamespace(
            id=i, name=f"Item{i}", quantity=1, unit="pcs", purchased=i >= 100
        )
        for i in range(1, 102)
    ]
    fetch = AsyncMock(
        side_effect=lambda *a, limit, offset, **kw: rows[offset : offset + limit]
    )
    move = AsyncMock(return_value=[rows[99]])
    monkeypatch.setattr(shopping, "get_shopping_items", fetch)
    monkeypatch.setattr(shopping, "transfer_shopping_items", move)
    url = "/app/partials/shopping"
    page = client.get(url).text
    assert 'name="item_id" value="100"' in page and "Item101" not in page
    assert "Item101" in client.get(url + "?page=2").text
    client.post(url + "/transfer-purchased", data={"item_id": "100", "quantity": "1"})
    assert move.await_args
    assert [i.item_id for i in move.await_args.args[2].items] == [100]


@pytest.mark.parametrize("tab", ["deals", "debts"])
def test_exchange_next_page(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tab: str
) -> None:
    rows = [
        SimpleNamespace(
            id=i,
            product_name=f"Debt{i}",
            status="paid",
            unit="pcs",
            remaining_quantity=0,
            original_quantity=1,
            items=[],
        )
        for i in range(1, 52)
    ]
    fetch = AsyncMock(
        side_effect=lambda *a, limit, offset, **kw: rows[offset : offset + limit]
    )
    monkeypatch.setattr(deals if tab == "deals" else debts, "get_" + tab, fetch)
    url = "/app/partials/exchange?tab=" + tab
    marker = "№51" if tab == "deals" else "Debt51"
    page = client.get(url).text
    assert marker not in page and "page=2" in page
    assert marker in client.get(url + "&page=2").text


def test_withdraw_confirmation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    deal = SimpleNamespace(
        id=9,
        status="accepted",
        initiator_id=1,
        initiator_confirmed=True,
        recipient_confirmed=False,
        items=[],
    )
    monkeypatch.setattr(deals, "get_deals", AsyncMock(return_value=[deal]))
    withdraw = AsyncMock()
    monkeypatch.setattr(deals, "withdraw_confirmation", withdraw)
    url = "/app/partials/deals/9/withdraw-confirmation"
    page = client.get("/app/partials/exchange").text
    assert url in page and "/9/cancel" not in page
    client.post(url)
    withdraw.assert_awaited_once()
    deal.initiator_id = 2
    page = client.get("/app/partials/exchange").text
    assert url not in page and "/9/cancel" not in page and "/9/confirm" in page


def test_manual_date_after_invalid_quantity(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from frontend import router

    monkeypatch.setattr(router, "get_history", AsyncMock(return_value=[]))
    response = client.post(
        "/app/partials/add-product/manual",
        data={
            "quantity": "1.5",
            "unit": "pcs",
            "name": "Яйца",
            "expires_on": "2099-12-30",
        },
    )
    assert 'value="2099-12-30"' in response.text


@pytest.mark.parametrize(
    "unit,minimum", [("pcs", "1"), ("g", "0.001"), ("ml", "0.001")]
)
def test_exchange_precision(unit: str, minimum: str) -> None:
    from decimal import Decimal

    from frontend import router

    product = dict(
        id=42,
        owner_id=2,
        unit=unit,
        quantity=Decimal("0.05"),
        available_quantity=Decimal("0.05"),
        reserved_quantity=0,
    )
    page = router.templates.get_template("partials/fridge.html").render(
        user=User(id=1),
        fridge={"id": 3},
        scope="block",
        unit_labels=router.UNIT_LABELS,
        products=[product],
        mine_products=[product],
    )
    form = page.split('id="req-form-42"')[1].split("</form>")[0]
    assert f'min="{minimum}"' in form.split('name="quantity"')[1].split("/>")[0]
    assert 'min="0.001"' in form.split('name="offered_quantity"')[1].split("/>")[0]


@pytest.mark.parametrize("tab", ["deals", "debts"])
def test_active_exchange_filter(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tab: str
) -> None:
    fetch = AsyncMock(return_value=[])
    monkeypatch.setattr(deals if tab == "deals" else debts, "get_" + tab, fetch)
    response = client.get(f"/app/partials/exchange?tab={tab}&active=true")
    assert fetch.await_args and fetch.await_args.kwargs["active_only"]
    assert "Все записи" in response.text
