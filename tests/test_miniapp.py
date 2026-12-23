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


def test_draft_dates_keep_position_and_default(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setitem(app.dependency_overrides, get_current_user, _fake_user)
    monkeypatch.setitem(app.dependency_overrides, get_session, _fake_session)
    save = AsyncMock()
    monkeypatch.setattr(products_service, "create_products", save)
    monkeypatch.setattr(products_service, "get_products", AsyncMock(return_value=[]))
    with TestClient(app) as client:
        res = client.post(
            "/app/partials/add-product/confirm-drafts",
            data={
                "name": ["Мука", "Сыр", "Молоко"],
                "unit": ["g", "pcs", "ml"],
                "quantity": ["100", "1", "200"],
                "expires_on": ["", "2099-01-02", ""],
            },
        )
    assert res.status_code == 200
    assert save.await_args is not None
    a, b, c = save.await_args.args[2]
    assert "expires_on" not in a.model_fields_set
    assert str(b.expires_on) == "2099-01-02" and b.expiry_source == "user"
    assert "expires_on" not in c.model_fields_set


def test_recipe_page_after_rollback(monkeypatch: MonkeyPatch) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import make_transient_to_detached

    from backend.models import Product
    from backend.modules.recipes import service, storage

    user = _fake_user()
    make_transient_to_detached(user)
    session = AsyncSession()
    session.add(user)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)
    monkeypatch.setattr(session, "get", AsyncMock(return_value=None))
    monkeypatch.setattr(
        storage, "get_saved_recipes", AsyncMock(return_value=[])
    )
    product = Product(
        id=1,
        owner_id=user.id,
        name="Яйца",
        unit="pcs",
        quantity=Decimal(3),
        reserved_quantity=Decimal(0),
    )
    monkeypatch.setattr(
        service, "get_available_products", AsyncMock(return_value=[product])
    )
    generate = AsyncMock()
    monkeypatch.setattr(service, "generate_text", generate)
    monkeypatch.setattr(service, "review_recipe", AsyncMock(return_value=None))
    with TestClient(app) as client:
        for unit, expected in [
            ("pcs", "Сохранить рецепт"),
            ("g", "ИИ изменил единицу измерения"),
        ]:
            generate.return_value = (
                '{"recipe":{"title":"Омлет","cooking_minutes":10,'
                '"ingredients":[{"product_id":1,"quantity":"2","unit":"'
                + unit
                + '"}],"steps":["Приготовить омлет"]}}'
            )
            if user not in session:
                session.add(user)
            res = client.post("/app/partials/recipes/generate")
            assert res.status_code == 200 and expected in res.text
            assert "Параметры генерации" in res.text
