from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from backend.core.database import get_session
from backend.core.dependencies import get_current_user
from backend.main import app
from backend.models import User
from backend.modules.fridges import service as fridges_service
from backend.modules.presets import service as presets_service
from backend.modules.products import service as products_service
from backend.modules.products.schemas import ProductRead
from frontend import router as frontend_router


def _fake_user() -> User:
    return User(
        id=1,
        telegram_id=123456789,
        name="Максим Петров",
        username="mpetrov",
        room="412",
        fridge_id=None,
    )


def _fake_session() -> AsyncMock:
    return AsyncMock()


def test_root_redirects_to_mini_app() -> None:
    client = TestClient(app)
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/app"


def test_mini_app_shell_and_static_css() -> None:
    client = TestClient(app)
    response = client.get("/app")
    assert response.status_code == 200
    assert "НЕЙМАРК" in response.text
    assert "telegram-web-app.js" in response.text
    assert "htmx.org" in response.text
    assert "/static/css/neimark.css" in response.text

    css_resp = client.get("/static/css/neimark.css")
    assert css_resp.status_code == 200
    assert "#141a21" in css_resp.text.lower()
    assert "#f08a5d" in css_resp.text.lower()
    assert "#8b95e8" in css_resp.text.lower()


def test_mini_app_partials_require_auth() -> None:
    client = TestClient(app)
    response = client.get("/app/partials/onboarding")
    assert response.status_code == 401


def test_mini_app_onboarding_and_add_product_authenticated(
    monkeypatch: MonkeyPatch,
) -> None:
    app.dependency_overrides[get_current_user] = _fake_user
    app.dependency_overrides[get_session] = _fake_session
    monkeypatch.setattr(frontend_router, "get_history", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        presets_service,
        "get_presets",
        AsyncMock(return_value=[]),
    )
    try:
        client = TestClient(app)

        onboarding = client.get("/app/partials/onboarding?invite=NEIMARK-K4-412")
        assert onboarding.status_code == 200
        assert "Создать блок кампуса" in onboarding.text
        assert "NEIMARK-K4-412" in onboarding.text
        assert "Персональный режим" in onboarding.text

        add_page = client.get(
            "/app/partials/add-product",
            params={
                "prefill_name": "Молоко",
                "prefill_qty": "1000",
                "prefill_unit": "ml",
            },
        )
        assert add_page.status_code == 200
        assert "GigaChat" in add_page.text
        assert "Open Food Facts" in add_page.text
        assert "Ручная карточка продукта" in add_page.text
        assert "Молоко" in add_page.text
        assert 'value="1000"' in add_page.text
        assert "1E+3" not in add_page.text
    finally:
        app.dependency_overrides.clear()


def test_mini_app_fridge_formats_quantities_without_scientific_notation(
    monkeypatch: MonkeyPatch,
) -> None:
    app.dependency_overrides[get_current_user] = _fake_user
    app.dependency_overrides[get_session] = _fake_session
    now = datetime.now(UTC)
    sample_product = ProductRead(
        id=42,
        owner_id=1,
        name="Молоко 3.2%",
        category=None,
        quantity=Decimal("1000.000"),
        reserved_quantity=Decimal("0.000"),
        available_quantity=Decimal("1000.000"),
        unit="ml",
        visibility="private",
        expires_on=None,
        expiry_source="none",
        barcode=None,
        created_at=now,
        updated_at=now,
        owner_name="Максим Петров",
        room="412",
    )
    monkeypatch.setattr(
        fridges_service, "get_current_fridge", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        products_service,
        "get_products",
        AsyncMock(return_value=[sample_product]),
    )
    try:
        client = TestClient(app)
        resp = client.get("/app/partials/fridge")
        assert resp.status_code == 200
        assert "1000 мл" in resp.text
        assert "1E+3" not in resp.text
        assert "1e+3" not in resp.text.lower()
    finally:
        app.dependency_overrides.clear()
