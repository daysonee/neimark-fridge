import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.ai.images import read_image
from backend.modules.ai.service import recognize_image, recognize_products
from backend.modules.barcodes.service import lookup_barcode
from backend.modules.deals import service as deals_service
from backend.modules.deals.schemas import DealCreate, DealType
from backend.modules.debts import service as debts_service
from backend.modules.debts.schemas import DebtReturnCreate, DebtReturnRead
from backend.modules.fridges import membership as fridges_membership
from backend.modules.fridges import service as fridges_service
from backend.modules.fridges.schemas import (
    FridgeCreate,
    FridgeJoin,
    LeavePreview,
    LeaveRequest,
    MembershipUpdate,
)
from backend.modules.history.schemas import HistoryRead
from backend.modules.history.service import MOSCOW, get_history
from backend.modules.presets import service as presets_service
from backend.modules.presets.schemas import PresetCreate, PresetItemCreate
from backend.modules.products import service as products_service
from backend.modules.products.schemas import (
    ProductAdjust,
    ProductConsume,
    ProductCreate,
    ProductUpdate,
    Unit,
    Visibility,
)
from backend.modules.recipes import service as recipes_service
from backend.modules.recipes import storage as recipes_storage
from backend.modules.recipes.schemas import (
    IngredientDraft,
    RecipeCookRequest,
    RecipeCreate,
    RecipeRequest,
    RecipeResponse,
)
from backend.modules.shopping import service as shopping_service
from backend.modules.shopping.schemas import (
    ShoppingItemCreate,
    ShoppingItemUpdate,
    ShoppingSource,
    ShoppingTransferItem,
    ShoppingTransferRequest,
)
from backend.modules.statistics import service as statistics_service
from backend.modules.statistics.schemas import (
    RecommendationsResponse,
    StatisticsPeriod,
)
from backend.modules.users import service as users_service
from backend.modules.users.schemas import SettingsUpdate

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.globals["new_operation_id"] = uuid4

router = APIRouter(tags=["MiniApp"])

UNIT_LABELS: dict[str, str] = {
    "g": "г",
    "ml": "мл",
    "pcs": "шт",
}

EVENT_LABELS: dict[str, str] = {
    "added": "Добавлено",
    "consumed": "Съедено",
    "discarded": "Утилизировано",
    "correction": "Корректировка",
    "transfer_out": "Передано",
    "transfer_in": "Получено",
    "updated": "Изменено",
}

DEAL_STATUS_LABELS: dict[str, str] = {
    "pending": "Ожидает ответа",
    "accepted": "Зарезервировано",
    "completed": "Завершена",
    "rejected": "Отклонена",
    "cancelled": "Отменена",
}

SOURCE_LABELS: dict[str, str] = {
    "manual": "Вручную",
    "preset": "Набор",
    "recipe": "Рецепт",
}


def format_qty(value: Decimal | int | float | str | None) -> str:
    """Форматирует количество без экспоненциальной записи (1E+3 -> 1000)."""
    if value is None:
        return ""
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if dec == 0:
        return "0"
    rendered = format(dec, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


templates.env.filters["qty"] = format_qty


def _parse_decimal(raw: str) -> Decimal:
    try:
        return Decimal(raw.strip().replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError("Некорректное числовое значение") from exc


def _parse_date(raw: str | None) -> date | None:
    if not raw or not raw.strip():
        return None
    return date.fromisoformat(raw.strip())


def _user_initials(name: str) -> str:
    parts = [part for part in name.strip().split() if part]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return name.strip()[:2].upper() or "НМ"


def _render(
    request: Request,
    template_name: str,
    context: dict[str, Any],
) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context={
            "unit_labels": UNIT_LABELS,
            "event_labels": EVENT_LABELS,
            "deal_status_labels": DEAL_STATUS_LABELS,
            "source_labels": SOURCE_LABELS,
            "today": datetime.now(MOSCOW).date(),
            **context,
        },
    )


async def _render_fridge_page(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    *,
    scope: Literal["mine", "block", "admin"] = "mine",
    category: str | None = None,
    message: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    fridge = await fridges_service.get_current_fridge(session, user)
    effective_scope: Literal["mine", "block", "admin"] = (
        scope if fridge is not None else "mine"
    )
    mine_all = await products_service.get_products(session, user, "mine", limit=None)
    block_all = (
        await products_service.get_products(session, user, "block", limit=None)
        if fridge is not None
        else []
    )
    if effective_scope == "admin":
        source_for_cats = await products_service.get_products(
            session, user, "admin", limit=None
        )
    else:
        source_for_cats = mine_all if effective_scope == "mine" else block_all
    products = [p for p in source_for_cats if not category or p.category == category]
    categories = sorted({p.category for p in source_for_cats if p.category})

    soon_limit = datetime.now(MOSCOW).date() + timedelta(days=3)
    expiring_soon = sorted(
        [
            p
            for p in mine_all
            if p.expires_on is not None and p.expires_on <= soon_limit
        ],
        key=lambda p: p.expires_on or date.max,
    )

    return _render(
        request,
        "partials/fridge.html",
        {
            "user": user,
            "fridge": fridge,
            "scope": effective_scope,
            "category": category,
            "categories": categories,
            "products": products,
            "mine_products": mine_all,
            "mine_count": len(mine_all),
            "block_count": len(block_all),
            "expiring_soon": expiring_soon,
            "message": message,
            "error": error,
        },
    )


async def _render_exchange_page(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    *,
    tab: Literal["deals", "debts"] = "deals",
    page: int = 1,
    active: bool = False,
    message: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    fridge = await fridges_service.get_current_fridge(session, user)
    offset = (page - 1) * 50
    deals = (
        await deals_service.get_deals(
            session,
            user.id,
            limit=51,
            offset=offset if tab == "deals" else 0,
            active_only=active,
        )
        if fridge is not None
        else []
    )
    debts = (
        await debts_service.get_debts(
            session,
            user.id,
            None,
            limit=51,
            offset=offset if tab == "debts" else 0,
            active_only=active,
        )
        if fridge is not None
        else []
    )
    has_next = len(deals if tab == "deals" else debts) > 50

    def count_label(size: int, current: bool) -> str:
        count = (offset if current else 0) + min(size, 50)
        return f"{count}+" if size > 50 else str(count)

    deal_count = count_label(len(deals), tab == "deals")
    debt_count = count_label(len(debts), tab == "debts")
    deals, debts = deals[:50], debts[:50]
    pending_returns: dict[int, DebtReturnRead] = {}
    for debt in debts if tab == "debts" else []:
        if debt.status == "active" and debt.creditor_id == user.id:
            detail = await debts_service.get_user_debt(session, user.id, debt.id)
            pending = next(
                (r for r in detail.returns if r.status == "pending"),
                None,
            )
            if pending is not None:
                pending_returns[debt.id] = DebtReturnRead.model_validate(pending)

    return _render(
        request,
        "partials/exchange.html",
        {
            "user": user,
            "fridge": fridge,
            "tab": tab,
            "active": active,
            "deal_count": deal_count,
            "debt_count": debt_count,
            "page": page,
            "has_next": has_next,
            "deals": deals,
            "debts": debts,
            "pending_returns": pending_returns,
            "message": message,
            "error": error,
        },
    )


async def _render_recipes_page(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    *,
    generated: RecipeResponse | None = None,
    options: RecipeRequest | None = None,
    message: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    settings = options or await users_service.get_settings(session, user.id)
    saved_recipes = await recipes_storage.get_saved_recipes(
        session, user.id, limit=30, offset=0
    )
    generated_json = generated.model_dump_json() if generated is not None else ""
    return _render(
        request,
        "partials/recipes.html",
        {
            "user": user,
            "settings": settings,
            "generated": generated,
            "generated_json": generated_json,
            "saved_recipes": saved_recipes,
            "message": message,
            "error": error,
        },
    )


async def _render_shopping_page(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    *,
    page: int = 1,
    message: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    items = await shopping_service.get_shopping_items(
        session, user.id, purchased=None, limit=101, offset=(page - 1) * 100
    )
    presets = await presets_service.get_presets(session, user.id, limit=30, offset=0)
    has_next = len(items) > 100
    items = items[:100]
    purchased_count = sum(1 for item in items if item.purchased)
    return _render(
        request,
        "partials/shopping.html",
        {
            "user": user,
            "items": items,
            "page": page,
            "has_next": has_next,
            "presets": presets,
            "purchased_count": purchased_count,
            "message": message,
            "error": error,
        },
    )


async def _render_profile_page(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    *,
    period: StatisticsPeriod = "week",
    recommendations: RecommendationsResponse | None = None,
    leave_preview: LeavePreview | None = None,
    message: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    fridge = await fridges_service.get_current_fridge(session, user)
    members = (
        await fridges_service.get_fridge_members(session, user)
        if fridge is not None
        else []
    )
    invite_code = fridge.invite_code if fridge is not None else None
    stats = await statistics_service.get_statistics(session, user.id, period)
    settings = await users_service.get_settings(session, user.id)
    return _render(
        request,
        "partials/profile.html",
        {
            "user": user,
            "initials": _user_initials(user.name),
            "fridge": fridge,
            "members": members,
            "invite_code": invite_code,
            "stats": stats,
            "period": period,
            "settings": settings,
            "recommendations": recommendations,
            "leave_preview": leave_preview,
            "message": message,
            "error": error,
        },
    )


@router.get("/", include_in_schema=False)
async def root_redirect() -> RedirectResponse:
    """Перенаправляет корень на Telegram Mini App."""
    return RedirectResponse(url="/app")


@router.get("/app", response_class=HTMLResponse)
async def mini_app_shell(request: Request) -> HTMLResponse:
    """Оболочка Telegram Mini App в фирменном стиле НЕЙМАРК."""
    return _render(request, "base.html", {})


@router.get("/app/partials/home", response_class=HTMLResponse)
async def partial_home(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    """Открывает холодильник или онбординг при первом входе."""
    if user.fridge_id is None:
        mine = await products_service.get_products(session, user, "mine", None, None)
        if not mine:
            return _render(
                request,
                "partials/onboarding.html",
                {"user": user, "invite_code": None, "error": None},
            )
    return await _render_fridge_page(request, session, user)


@router.get("/app/partials/onboarding", response_class=HTMLResponse)
async def partial_onboarding(
    request: Request,
    user: CurrentUser,
    invite: str | None = None,
) -> HTMLResponse:
    """Экран выбора режима / создания / вступления в блок."""
    return _render(
        request,
        "partials/onboarding.html",
        {"user": user, "invite_code": invite, "error": None},
    )


@router.post("/app/partials/fridges/create", response_class=HTMLResponse)
async def partial_create_fridge(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    name: str = Form(...),
    room: str = Form(...),
) -> HTMLResponse:
    try:
        data = FridgeCreate(name=name, room=room)
        fridge = await fridges_service.create_fridge(session, user.id, data)
        user.fridge_id = fridge.id
        user.room = data.room
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return _render(
            request,
            "partials/onboarding.html",
            {"user": user, "invite_code": None, "error": str(detail)},
        )
    return await _render_fridge_page(
        request,
        session,
        user,
        message=f"Блок «{fridge.name}» создан! Код приглашения: {fridge.invite_code}",
    )


@router.post("/app/partials/fridges/join", response_class=HTMLResponse)
async def partial_join_fridge(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    code: str = Form(...),
    room: str = Form(...),
) -> HTMLResponse:
    try:
        data = FridgeJoin(code=code, room=room)
        fridge = await fridges_service.join_fridge(session, user.id, data)
        user.fridge_id = fridge.id
        user.room = data.room
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return _render(
            request,
            "partials/onboarding.html",
            {"user": user, "invite_code": code, "error": str(detail)},
        )
    return await _render_fridge_page(
        request,
        session,
        user,
        message=f"Вы присоединились к блоку «{fridge.name}»!",
    )


@router.get("/app/partials/fridge", response_class=HTMLResponse)
async def partial_fridge(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    scope: Literal["mine", "block", "admin"] = "mine",
    category: str | None = None,
) -> HTMLResponse:
    return await _render_fridge_page(
        request, session, user, scope=scope, category=category
    )


@router.post(
    "/app/partials/products/{product_id}/quick-consume",
    response_class=HTMLResponse,
)
async def partial_quick_consume(
    product_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    operation_id: Annotated[UUID, Form()],
    scope: Literal["mine", "admin"] = "mine",
) -> HTMLResponse:
    try:
        await products_service.consume_product(
            session,
            user,
            product_id,
            ProductConsume(mode="partial", quantity=Decimal("1"), reason="consumed"),
            operation_id,
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_fridge_page(
            request, session, user, scope=scope, error=str(detail)
        )
    return await _render_fridge_page(
        request, session, user, scope=scope, message="Списано −1 шт"
    )


@router.post(
    "/app/partials/products/{product_id}/consume-full",
    response_class=HTMLResponse,
)
async def partial_consume_full(
    product_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    operation_id: Annotated[UUID, Form()],
    scope: Literal["mine", "admin"] = "mine",
) -> HTMLResponse:
    try:
        await products_service.consume_product(
            session,
            user,
            product_id,
            ProductConsume(mode="full", reason="consumed"),
            operation_id,
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_fridge_page(
            request, session, user, scope=scope, error=str(detail)
        )
    return await _render_fridge_page(
        request, session, user, scope=scope, message="Списано всё доступное количество"
    )


@router.post(
    "/app/partials/products/{product_id}/toggle-visibility",
    response_class=HTMLResponse,
)
async def partial_toggle_visibility(
    product_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    scope: Literal["mine", "admin"] = "mine",
) -> HTMLResponse:
    try:
        product = await products_service.get_product(session, user, product_id)
        new_vis: Visibility = "public" if product.visibility == "private" else "private"
        await products_service.update_product(
            session, user, product_id, ProductUpdate(visibility=new_vis)
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_fridge_page(
            request, session, user, scope=scope, error=str(detail)
        )
    return await _render_fridge_page(
        request, session, user, scope=scope, message="Видимость обновлена"
    )


@router.post(
    "/app/partials/products/{product_id}/consume-partial",
    response_class=HTMLResponse,
)
async def partial_consume_partial(
    product_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    operation_id: Annotated[UUID, Form()],
    quantity: Annotated[str, Form()],
    reason: Annotated[Literal["consumed", "discarded"], Form()] = "consumed",
    scope: Literal["mine", "admin"] = "mine",
) -> HTMLResponse:
    try:
        product = await products_service.get_product(session, user, product_id)
        qty = _parse_decimal(quantity)
        consume_data = ProductConsume(mode="partial", quantity=qty, reason=reason)
        await products_service.consume_product(
            session, user, product_id, consume_data, operation_id
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_fridge_page(
            request, session, user, scope=scope, error=str(detail)
        )
    verb = "Утилизировано" if reason == "discarded" else "Списано"
    unit_label = UNIT_LABELS.get(product.unit, product.unit)
    return await _render_fridge_page(
        request,
        session,
        user,
        scope=scope,
        message=f"{verb}: {format_qty(qty)} {unit_label}",
    )


@router.post(
    "/app/partials/products/{product_id}/adjust",
    response_class=HTMLResponse,
)
async def partial_adjust_product(
    product_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    remaining_quantity: Annotated[str, Form()],
    scope: Literal["mine", "admin"] = "mine",
) -> HTMLResponse:
    try:
        await products_service.adjust_product(
            session,
            user,
            product_id,
            ProductAdjust(remaining_quantity=_parse_decimal(remaining_quantity)),
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_fridge_page(
            request, session, user, scope=scope, error=str(detail)
        )
    return await _render_fridge_page(
        request, session, user, scope=scope, message="Остаток скорректирован"
    )


@router.post("/app/partials/products/{product_id}/edit", response_class=HTMLResponse)
async def partial_edit_product(
    product_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    name: Annotated[str, Form()],
    category: Annotated[str, Form()] = "",
    expires_on: Annotated[str, Form()] = "",
    scope: Literal["mine", "admin"] = "mine",
) -> HTMLResponse:
    try:
        current = await products_service.get_product(session, user, product_id)
        changes: dict[str, Any] = {"name": name, "category": category.strip() or None}
        expiry = _parse_date(expires_on)
        if expiry != current.expires_on:
            changes["expires_on"] = expiry
        await products_service.update_product(
            session, user, product_id, ProductUpdate(**changes)
        )
    except (HTTPException, ValueError) as exc:
        detail = (
            exc.detail
            if isinstance(exc, HTTPException)
            else "Проверьте название, категорию и дату"
        )
        return await _render_fridge_page(
            request, session, user, scope=scope, error=str(detail)
        )
    return await _render_fridge_page(
        request, session, user, scope=scope, message="Карточка обновлена"
    )


async def _render_add_product_page(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    *,
    drafts: object = None,
    prefill: object = None,
    ai_text: str | None = None,
    message: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    raw_history = await get_history(
        session, user.id, event_type="added", limit=20, offset=0
    )
    seen_names: set[str] = set()
    recent_history: list[HistoryRead] = []
    for ev in raw_history:
        key = ev.product_name.strip().lower()
        if key not in seen_names:
            seen_names.add(key)
            recent_history.append(HistoryRead.model_validate(ev))
        if len(recent_history) >= 8:
            break
    presets = await presets_service.get_presets(session, user.id, limit=20, offset=0)
    return _render(
        request,
        "partials/add_product.html",
        {
            "user": user,
            "drafts": drafts,
            "prefill": prefill,
            "ai_text": ai_text,
            "recent_history": recent_history,
            "presets": presets,
            "message": message,
            "error": error,
        },
    )


@router.get("/app/partials/add-product", response_class=HTMLResponse)
async def partial_add_product(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    prefill_name: str | None = None,
    prefill_qty: str | None = None,
    prefill_unit: Unit | None = None,
) -> HTMLResponse:
    prefill: dict[str, Any] | None = None
    if prefill_name:
        prefill = {
            "name": prefill_name,
            "quantity": _parse_decimal(prefill_qty) if prefill_qty else None,
            "unit": prefill_unit or "pcs",
            "category": None,
            "barcode": None,
        }
    return await _render_add_product_page(
        request, session, user, prefill=prefill
    )


@router.post(
    "/app/partials/add-product/preset/{preset_id}",
    response_class=HTMLResponse,
)
async def partial_add_product_from_preset(
    preset_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    try:
        presets = await presets_service.get_presets(
            session, user.id, limit=100, offset=0
        )
        preset = next((p for p in presets if p.id == preset_id), None)
        if preset is None:
            raise HTTPException(status_code=404, detail="Набор не найден")
        items = [
            ProductCreate(
                name=it.name,
                quantity=it.quantity,
                unit=it.unit,
                category=it.category,
                barcode=it.barcode,
            )
            for it in preset.items
        ]
        await products_service.create_products(session, user, items)
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_add_product_page(
            request, session, user, error=str(detail)
        )
    return await _render_fridge_page(
        request,
        session,
        user,
        message=f"Набор «{preset.name}» добавлен в холодильник ({len(items)} шт.)",
    )


@router.post("/app/partials/add-product/manual", response_class=HTMLResponse)
async def partial_add_product_manual(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    name: Annotated[str, Form()],
    quantity: Annotated[str, Form()],
    unit: Annotated[Unit, Form()],
    category: Annotated[str | None, Form()] = None,
    expires_on: Annotated[str | None, Form()] = None,
    visibility: Annotated[str | None, Form()] = None,
    barcode: Annotated[str | None, Form()] = None,
) -> HTMLResponse:
    """Проверяет ручную карточку и сохраняет продукт"""
    try:
        vis: Visibility | None = (
            cast(Visibility, visibility)
            if visibility in {"private", "public"}
            else None
        )
        data: dict[str, Any] = {
            "name": name,
            "quantity": _parse_decimal(quantity),
            "unit": unit,
            "category": category or None,
            "visibility": vis,
            "barcode": barcode or None,
        }
        if expires_on:
            data["expires_on"] = expires_on
        item = ProductCreate.model_validate(data)
        await products_service.create_products(session, user, [item])
    except ValidationError as exc:
        error = exc.errors()[0]
        detail = error.get("ctx", {}).get("error") or error["msg"]
        return await _render_add_product_page(
            request, session, user, prefill=data, error=str(detail)
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_add_product_page(
            request,
            session,
            user,
            error=str(detail),
        )
    return await _render_fridge_page(
        request, session, user, message=f"Добавлен продукт «{name}»"
    )


@router.post("/app/partials/add-product/ai-text", response_class=HTMLResponse)
async def partial_add_product_ai_text(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    text: str = Form(...),
) -> HTMLResponse:
    """Распознаёт текст покупок после освобождения соединения с БД"""
    session.expunge(user)
    await session.rollback()
    try:
        result = await recognize_products(text)
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_add_product_page(
            request,
            session,
            user,
            ai_text=text,
            error=str(detail),
        )
    return await _render_add_product_page(
        request,
        session,
        user,
        drafts=result.items,
        ai_text=text,
        message="; ".join(result.warnings) if result.warnings else None,
    )


@router.post("/app/partials/add-product/ai-image", response_class=HTMLResponse)
async def partial_add_product_ai_image(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    file: UploadFile,
    mode: Literal["receipt", "photo"] = Form(default="receipt"),
) -> HTMLResponse:
    session.expunge(user)
    await session.rollback()
    try:
        image = await read_image(file)
        result = await recognize_image(image=image, mode=mode)
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_add_product_page(
            request,
            session,
            user,
            error=str(detail),
        )
    return await _render_add_product_page(
        request,
        session,
        user,
        drafts=result.items,
        message="; ".join(result.warnings) if result.warnings else None,
    )


@router.post("/app/partials/add-product/confirm-drafts", response_class=HTMLResponse)
async def partial_confirm_drafts(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    name: Annotated[list[str], Form()],
    quantity: Annotated[list[str], Form()],
    unit: Annotated[list[Unit], Form()],
    category: Annotated[list[str] | None, Form()] = None,
    expires_on: Annotated[list[str] | None, Form()] = None,
) -> HTMLResponse:
    try:
        cats = category or []
        dates = expires_on or [""] * len(name)
        if len(dates) != len(name):
            raise ValueError("Проверьте даты продуктов")
        items: list[ProductCreate] = []
        for idx, item_name in enumerate(name):
            cat = cats[idx] if idx < len(cats) and cats[idx].strip() else None
            items.append(
                ProductCreate(
                    name=item_name,
                    quantity=_parse_decimal(quantity[idx]),
                    unit=unit[idx],
                    category=cat,
                    **(
                        {"expires_on": date.fromisoformat(dates[idx])}
                        if dates[idx]
                        else {}
                    ),
                )
            )
        await products_service.create_products(session, user, items)
    except (HTTPException, ValueError, IndexError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_add_product_page(
            request,
            session,
            user,
            error=str(detail),
        )
    return await _render_fridge_page(
        request, session, user, message=f"Добавлено продуктов: {len(items)}"
    )


@router.post("/app/partials/add-product/barcode", response_class=HTMLResponse)
async def partial_lookup_barcode(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    code: str = Form(...),
) -> HTMLResponse:
    session.expunge(user)
    await session.rollback()
    try:
        draft = await lookup_barcode(code.strip())
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_add_product_page(
            request,
            session,
            user,
            error=str(detail),
        )
    return await _render_add_product_page(
        request,
        session,
        user,
        prefill=draft,
        message=f"Найден товар по штрихкоду {code.strip()}. Проверьте поля ниже.",
    )


@router.get("/app/partials/exchange", response_class=HTMLResponse)
async def partial_exchange(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    tab: Literal["deals", "debts"] = "deals",
    page: Annotated[int, Query(ge=1, le=1000000)] = 1,
    active: bool = False,
) -> HTMLResponse:
    return await _render_exchange_page(
        request, session, user, tab=tab, page=page, active=active
    )


@router.post("/app/partials/deals/create", response_class=HTMLResponse)
async def partial_create_deal(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    product_id: Annotated[int, Form()],
    deal_type: Annotated[DealType, Form()],
    quantity: Annotated[str, Form()],
    offered_product_id: Annotated[str | None, Form()] = None,
    offered_quantity: Annotated[str | None, Form()] = None,
) -> HTMLResponse:
    try:
        off_pid = (
            int(offered_product_id)
            if offered_product_id and offered_product_id.strip()
            else None
        )
        off_qty = (
            _parse_decimal(offered_quantity)
            if offered_quantity and offered_quantity.strip()
            else None
        )
        await deals_service.create_deal(
            session,
            user,
            DealCreate(
                deal_type=deal_type,
                product_id=product_id,
                quantity=_parse_decimal(quantity),
                offered_product_id=off_pid if deal_type == "swap" else None,
                offered_quantity=off_qty if deal_type == "swap" else None,
            ),
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_exchange_page(request, session, user, error=str(detail))
    return await _render_exchange_page(
        request, session, user, tab="deals", message="Запрос отправлен соседу!"
    )


@router.post("/app/partials/deals/{deal_id}/{action}", response_class=HTMLResponse)
async def partial_deal_action(
    deal_id: int,
    action: Literal["accept", "reject", "confirm", "cancel", "withdraw-confirmation"],
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    try:
        if action == "accept":
            await deals_service.accept_deal(session, user.id, deal_id)
            msg = f"Сделка №{deal_id} принята"
        elif action == "reject":
            await deals_service.reject_deal(session, user.id, deal_id)
            msg = f"Сделка №{deal_id} отклонена"
        elif action == "confirm":
            await deals_service.confirm_deal(session, user.id, deal_id)
            msg = f"Передача по сделке №{deal_id} подтверждена"
        elif action == "withdraw-confirmation":
            await deals_service.withdraw_confirmation(session, user.id, deal_id)
            msg = f"Подтверждение сделки №{deal_id} отозвано"
        else:
            await deals_service.cancel_deal(session, user.id, deal_id)
            msg = f"Сделка №{deal_id} отменена"
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_exchange_page(request, session, user, error=str(detail))
    return await _render_exchange_page(request, session, user, tab="deals", message=msg)


@router.post(
    "/app/partials/debts/{debt_id}/return-request",
    response_class=HTMLResponse,
)
async def partial_debt_return_request(
    debt_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    operation_id: Annotated[UUID, Form()],
    quantity: str = Form(...),
) -> HTMLResponse:
    try:
        await debts_service.request_debt_return(
            session,
            user.id,
            debt_id,
            DebtReturnCreate(quantity=_parse_decimal(quantity)),
            operation_id,
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_exchange_page(
            request, session, user, tab="debts", error=str(detail)
        )
    return await _render_exchange_page(
        request,
        session,
        user,
        tab="debts",
        message="Заявка на возврат отправлена кредитору",
    )


@router.post(
    "/app/partials/debts/{debt_id}/direct-return",
    response_class=HTMLResponse,
)
async def partial_debt_direct_return(
    debt_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    operation_id: Annotated[UUID, Form()],
    quantity: str = Form(...),
) -> HTMLResponse:
    try:
        await debts_service.register_direct_return(
            session,
            user.id,
            debt_id,
            DebtReturnCreate(quantity=_parse_decimal(quantity)),
            operation_id,
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_exchange_page(
            request, session, user, tab="debts", error=str(detail)
        )
    return await _render_exchange_page(
        request, session, user, tab="debts", message="Возврат долга подтверждён"
    )


@router.post(
    "/app/partials/debts/{debt_id}/return-requests/{request_id}/{decision}",
    response_class=HTMLResponse,
)
async def partial_debt_return_resolve(
    debt_id: int,
    request_id: int,
    decision: Literal["confirm", "reject"],
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    try:
        await debts_service.resolve_return_request(
            session,
            user.id,
            debt_id,
            request_id,
            approve=(decision == "confirm"),
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_exchange_page(
            request, session, user, tab="debts", error=str(detail)
        )
    msg = (
        "Заявка на возврат подтверждена"
        if decision == "confirm"
        else "Заявка на возврат отклонена"
    )
    return await _render_exchange_page(
        request, session, user, tab="debts", message=msg
    )


@router.post("/app/partials/debts/{debt_id}/forgive", response_class=HTMLResponse)
async def partial_debt_forgive(
    debt_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    try:
        await debts_service.forgive_debt(session, user.id, debt_id)
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_exchange_page(
            request, session, user, tab="debts", error=str(detail)
        )
    return await _render_exchange_page(
        request, session, user, tab="debts", message="Долг прощён"
    )


@router.get("/app/partials/recipes", response_class=HTMLResponse)
async def partial_recipes(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    return await _render_recipes_page(request, session, user)


@router.post("/app/partials/recipes/generate", response_class=HTMLResponse)
async def partial_recipes_generate(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    servings: int = Form(default=1),
    max_cooking_minutes: int = Form(default=60),
    prioritize_expiring: bool = Form(default=False),
    allow_neighbor_products: bool = Form(default=False),
    allow_extra_purchases: bool = Form(default=False),
) -> HTMLResponse:
    # Сервис освобождает соединение через rollback до вызова GigaChat.
    # Шаблону нужны уже загруженные поля пользователя и при ошибке генерации.
    session.expunge(user)
    options = None
    try:
        options = RecipeRequest(
            servings=servings,
            max_cooking_minutes=max_cooking_minutes,
            prioritize_expiring=prioritize_expiring,
            allow_neighbor_products=allow_neighbor_products,
            allow_extra_purchases=allow_extra_purchases,
        )
        recipe = await recipes_service.generate_recipe(session, user.id, options)
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_recipes_page(
            request, session, user, options=options, error=str(detail)
        )
    return await _render_recipes_page(
        request, session, user, options=options, generated=recipe
    )


@router.post("/app/partials/recipes/save", response_class=HTMLResponse)
async def partial_recipes_save(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    payload_json: str = Form(...),
) -> HTMLResponse:
    try:
        raw = json.loads(payload_json)
        data = RecipeCreate.model_validate(raw)
        saved = await recipes_storage.save_recipe(session, user.id, data)
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_recipes_page(request, session, user, error=str(detail))
    return await _render_recipes_page(
        request, session, user, message=f"Рецепт «{saved.title}» сохранён"
    )


@router.post("/app/partials/recipes/{recipe_id}/cook", response_class=HTMLResponse)
async def partial_recipes_cook(
    recipe_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    operation_id: Annotated[UUID, Form()],
) -> HTMLResponse:
    try:
        saved_list = await recipes_storage.get_saved_recipes(
            session, user.id, limit=100, offset=0
        )
        target = next((r for r in saved_list if r.id == recipe_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail="Рецепт не найден")
        own_ings = [
            IngredientDraft(product_id=ing.product_id, quantity=ing.quantity)
            for ing in target.ingredients
            if ing.status == "own" and ing.product_id is not None
        ]
        if not own_ings:
            raise ValueError("В рецепте нет ваших продуктов для списания")
        res = await recipes_storage.cook_recipe(
            session,
            user.id,
            recipe_id,
            RecipeCookRequest(request_id=operation_id, ingredients=own_ings),
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_recipes_page(request, session, user, error=str(detail))
    return await _render_recipes_page(request, session, user, message=res.message)


@router.get("/app/partials/shopping", response_class=HTMLResponse)
async def partial_shopping(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    page: Annotated[int, Query(ge=1, le=1000000)] = 1,
) -> HTMLResponse:
    return await _render_shopping_page(request, session, user, page=page)


@router.post("/app/partials/shopping/add", response_class=HTMLResponse)
async def partial_shopping_add(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    name: Annotated[str, Form()],
    quantity: Annotated[str, Form()],
    unit: Annotated[Unit, Form()],
    source: Annotated[ShoppingSource, Form()] = "manual",
) -> HTMLResponse:
    try:
        await shopping_service.create_shopping_item(
            session,
            user.id,
            ShoppingItemCreate(
                name=name,
                quantity=_parse_decimal(quantity),
                unit=unit,
                source=source,
            ),
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_shopping_page(request, session, user, error=str(detail))
    return await _render_shopping_page(
        request, session, user, message=f"Добавлено в покупки: {name}"
    )


@router.post("/app/partials/shopping/{item_id}/toggle", response_class=HTMLResponse)
async def partial_shopping_toggle(
    item_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    purchased: bool = Form(...),
) -> HTMLResponse:
    try:
        await shopping_service.update_shopping_item(
            session, user.id, item_id, ShoppingItemUpdate(purchased=purchased)
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_shopping_page(request, session, user, error=str(detail))
    return await _render_shopping_page(request, session, user)


@router.delete("/app/partials/shopping/{item_id}", response_class=HTMLResponse)
async def partial_shopping_delete(
    item_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    try:
        await shopping_service.delete_shopping_item(session, user.id, item_id)
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_shopping_page(request, session, user, error=str(detail))
    return await _render_shopping_page(request, session, user)


@router.post("/app/partials/shopping/transfer-purchased", response_class=HTMLResponse)
async def partial_shopping_transfer(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    item_id: Annotated[list[int], Form()],
    quantity: Annotated[list[Decimal], Form()],
) -> HTMLResponse:
    try:
        if len(item_id) != len(quantity):
            raise ValueError("Обновите список покупок")
        transfer_req = ShoppingTransferRequest(
            items=[
                ShoppingTransferItem(item_id=key, quantity=amount)
                for key, amount in zip(item_id, quantity, strict=True)
            ]
        )
        transferred = await shopping_service.transfer_shopping_items(
            session, user, transfer_req
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_shopping_page(request, session, user, error=str(detail))
    return await _render_shopping_page(
        request,
        session,
        user,
        message=f"Перенесено в холодильник: {len(transferred)} шт.",
    )


@router.post("/app/partials/presets/create", response_class=HTMLResponse)
async def partial_preset_create(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    preset_name: Annotated[str, Form()],
    item_name: Annotated[str, Form()],
    item_quantity: Annotated[str, Form()],
    item_unit: Annotated[Unit, Form()],
) -> HTMLResponse:
    try:
        preset = await presets_service.create_preset(
            session,
            user.id,
            PresetCreate(
                name=preset_name,
                items=[
                    PresetItemCreate(
                        name=item_name,
                        quantity=_parse_decimal(item_quantity),
                        unit=item_unit,
                    )
                ],
            ),
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_shopping_page(request, session, user, error=str(detail))
    return await _render_shopping_page(
        request, session, user, message=f"Набор «{preset.name}» создан"
    )


@router.post("/app/partials/presets/{preset_id}/apply", response_class=HTMLResponse)
async def partial_preset_apply(
    preset_id: int,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    try:
        presets = await presets_service.get_presets(
            session, user.id, limit=100, offset=0
        )
        preset = next((p for p in presets if p.id == preset_id), None)
        if preset is None:
            raise HTTPException(status_code=404, detail="Набор не найден")
        for item in preset.items:
            await shopping_service.create_shopping_item(
                session,
                user.id,
                ShoppingItemCreate(
                    name=item.name,
                    quantity=item.quantity,
                    unit=item.unit,
                    category=item.category,
                    source="preset",
                ),
            )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_shopping_page(request, session, user, error=str(detail))
    return await _render_shopping_page(
        request,
        session,
        user,
        message=f"Набор «{preset.name}» добавлен в список покупок",
    )


@router.get("/app/partials/profile", response_class=HTMLResponse)
async def partial_profile(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    period: StatisticsPeriod = "week",
) -> HTMLResponse:
    return await _render_profile_page(request, session, user, period=period)


@router.post("/app/partials/profile/recommendations", response_class=HTMLResponse)
async def partial_profile_recommendations(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    period: Annotated[StatisticsPeriod, Form()] = "week",
) -> HTMLResponse:
    session.expunge(user)
    try:
        recs = await statistics_service.generate_recommendations(
            session, user.id, period
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_profile_page(
            request, session, user, period=period, error=str(detail)
        )
    return await _render_profile_page(
        request, session, user, period=period, recommendations=recs
    )


@router.post("/app/partials/profile/room", response_class=HTMLResponse)
async def partial_profile_room(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    room: str = Form(...),
) -> HTMLResponse:
    try:
        updated = await fridges_membership.update_membership(
            session, user.id, MembershipUpdate(room=room)
        )
        user.room = updated.room
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_profile_page(request, session, user, error=str(detail))
    return await _render_profile_page(
        request, session, user, message=f"Комната обновлена: {user.room}"
    )


@router.post("/app/partials/profile/settings", response_class=HTMLResponse)
async def partial_profile_settings(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    default_visibility: Annotated[Visibility, Form()],
    expiry_notification_days: Annotated[int, Form()],
    default_expiry_days: Annotated[str | None, Form()] = None,
    notify_expiry: Annotated[bool, Form()] = False,
    notify_deals: Annotated[bool, Form()] = False,
    notify_debt_returns: Annotated[bool, Form()] = False,
) -> HTMLResponse:
    try:
        exp_days = (
            int(default_expiry_days.strip())
            if default_expiry_days and default_expiry_days.strip()
            else None
        )
        await users_service.update_settings(
            session,
            user.id,
            SettingsUpdate(
                default_visibility=default_visibility,
                default_expiry_days=exp_days,
                expiry_notification_days=expiry_notification_days,
                notify_expiry=notify_expiry,
                notify_deals=notify_deals,
                notify_debt_returns=notify_debt_returns,
            ),
        )
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_profile_page(request, session, user, error=str(detail))
    return await _render_profile_page(
        request, session, user, message="Настройки сохранены"
    )


@router.get("/app/partials/profile/leave-preview", response_class=HTMLResponse)
async def partial_leave_preview(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> HTMLResponse:
    try:
        preview = await fridges_membership.get_leave_preview(session, user)
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return await _render_profile_page(request, session, user, error=str(detail))
    return await _render_profile_page(
        request, session, user, leave_preview=preview
    )


@router.post("/app/partials/profile/leave-confirm", response_class=HTMLResponse)
async def partial_leave_confirm(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    preview_json: Annotated[str, Form()],
) -> HTMLResponse:
    try:
        preview = LeavePreview.model_validate_json(preview_json)
        res = await fridges_membership.leave_fridge(
            session, user, LeaveRequest(confirm=True, preview=preview)
        )
        user.fridge_id = None
        user.room = None
    except (HTTPException, ValueError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        refreshed = None
        if isinstance(exc, HTTPException) and exc.status_code == 409 and user.fridge_id:
            refreshed = await fridges_membership.get_leave_preview(session, user)
        return await _render_profile_page(
            request, session, user, leave_preview=refreshed, error=str(detail)
        )
    return await _render_profile_page(request, session, user, message=res.message)


@router.get("/app/partials/history", response_class=HTMLResponse)
async def partial_history(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    event_type: str | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
) -> HTMLResponse:
    """Показывает историю с фильтрами по типу, названию и московским датам"""
    error = None
    events: list[HistoryRead] = []
    try:
        raw_events = await get_history(
            session,
            user.id,
            event_type=event_type or None,
            search=search or None,
            date_from=_parse_date(date_from),
            date_to=_parse_date(date_to),
            limit=limit,
        )
    except ValueError:
        error = "Укажите корректные даты"
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        error = exc.detail
    else:
        events = [HistoryRead.model_validate(ev) for ev in raw_events]
    return _render(
        request,
        "partials/history.html",
        {
            "user": user,
            "events": events,
            "event_type": event_type,
            "search": search,
            "date_from": date_from,
            "date_to": date_to,
            "moscow": MOSCOW,
            "error": error,
        },
    )
