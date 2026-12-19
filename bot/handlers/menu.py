from datetime import date, timedelta
from decimal import Decimal
from html import escape
from typing import Literal
from uuid import uuid4

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.types import User as TgUser

from backend.modules.products.schemas import ProductConsume, ProductRead
from backend.modules.recipes.schemas import RecipeRequest
from backend.modules.shopping.schemas import ShoppingTransferItem
from bot.api_client import BackendAPIError, BackendClient
from bot.formatting import format_qty, format_unit
from bot.handlers.start import to_telegram_user
from bot.keyboards import (
    BTN_ADD_HELP,
    BTN_BLOCK,
    BTN_EXCHANGE,
    BTN_EXPIRY,
    BTN_FRIDGE,
    BTN_RECIPE,
    BTN_SHOPPING,
    build_block_cancel_keyboard,
    build_block_inline_keyboard,
    build_block_leave_confirm_keyboard,
    build_consume_picker_keyboard,
    build_exchange_inline_keyboard,
    build_expiry_inline_keyboard,
    build_fridge_inline_keyboard,
    build_main_reply_keyboard,
    build_recipe_inline_keyboard,
    build_shopping_inline_keyboard,
)

router = Router(name="menu")


class BlockFlowState(StatesGroup):
    """Пошаговое создание блока, вход по инвайту и смена комнаты в боте."""

    creating_name = State()
    creating_room = State()
    joining_code = State()
    joining_room = State()
    editing_room = State()


def normalize_invite_input(raw: str) -> str:
    """Извлекает чистый инвайт-код из текста, ссылки t.me или ссылки Mini App."""
    cleaned = raw.strip()
    if "start=invite_" in cleaned:
        cleaned = cleaned.split("start=invite_", maxsplit=1)[1].split("&")[0]
    elif "invite=" in cleaned:
        cleaned = cleaned.split("invite=", maxsplit=1)[1].split("&")[0]
    elif cleaned.startswith("invite_"):
        cleaned = cleaned.removeprefix("invite_")
    return cleaned.strip()

DEAL_TYPE_LABELS: dict[str, str] = {
    "loan": "Одалживание",
    "swap": "Обмен",
    "gift": "Передача",
}

DEAL_STATUS_LABELS: dict[str, str] = {
    "pending": "Ожидает ответа",
    "accepted": "Зарезервировано",
    "completed": "Завершена",
    "rejected": "Отклонена",
    "cancelled": "Отменена",
}


async def _safe_edit(
    callback: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    if not isinstance(callback.message, Message):
        return
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


def _expiry_badge(expires_on: date | None, today: date) -> str:
    if expires_on is None:
        return ""
    days = (expires_on - today).days
    date_str = expires_on.strftime("%d.%m")
    if days < 0:
        return f" · 🔴 просрочено ({date_str})"
    if days == 0:
        return " · 🟠 истекает сегодня"
    if days <= 3:
        return f" · 🟡 до {date_str}"
    return f" · до {date_str}"


async def _build_fridge_view(
    tg_user: TgUser,
    api_client: BackendClient,
    scope: Literal["mine", "block"],
) -> tuple[str, InlineKeyboardMarkup]:
    auth = await api_client.authenticate_user(to_telegram_user(tg_user))
    has_fridge = auth.user.fridge_id is not None
    effective_scope: Literal["mine", "block"] = scope if has_fridge else "mine"
    products = await api_client.get_products(
        auth.access_token, scope=effective_scope, limit=25
    )

    title = (
        "🧊 <b>Мои продукты в холодильнике</b>"
        if effective_scope == "mine"
        else "🏘 <b>Публичные продукты блока</b>"
    )
    today = date.today()
    lines = [title]
    if products:
        lines.append("")
        for idx, prod in enumerate(products[:15], start=1):
            qty = format_qty(prod.available_quantity)
            unit = format_unit(prod.unit)
            cat = f" ({escape(prod.category)})" if prod.category else ""
            owner = ""
            if effective_scope == "block" and prod.owner_name:
                room = f", комн. {escape(prod.room)}" if prod.room else ""
                owner = f" — <i>{escape(prod.owner_name)}{room}</i>"
            exp = _expiry_badge(prod.expires_on, today)
            lines.append(
                f"{idx}. <b>{escape(prod.name)}</b> — {qty} {unit}{cat}{exp}{owner}"
            )
        if len(products) > 15:
            lines.append(f"\n<i>И ещё {len(products) - 15} поз.</i>")
    else:
        empty_note = (
            "\nПока пусто. Напишите в чат список покупок или отправьте фото чека!"
            if effective_scope == "mine"
            else "\nУ соседей по блоку пока нет публичных продуктов."
        )
        lines.append(empty_note)

    own_non_empty = effective_scope == "mine" and bool(products)
    kb = build_fridge_inline_keyboard(
        scope=effective_scope,
        has_fridge=has_fridge,
        has_own_products=own_non_empty,
    )
    return "\n".join(lines), kb


async def _build_expiry_view(
    tg_user: TgUser,
    api_client: BackendClient,
) -> tuple[str, InlineKeyboardMarkup]:
    auth = await api_client.authenticate_user(to_telegram_user(tg_user))
    products = await api_client.get_products(auth.access_token, scope="mine", limit=50)
    today = date.today()
    soon_limit = today + timedelta(days=3)
    expiring: list[ProductRead] = sorted(
        [
            prod
            for prod in products
            if prod.expires_on is not None and prod.expires_on <= soon_limit
        ],
        key=lambda p: p.expires_on or date.max,
    )

    lines = ["⏳ <b>Контроль сроков годности (ближайшие 3 дня)</b>\n"]
    if expiring:
        for idx, prod in enumerate(expiring[:12], start=1):
            qty = format_qty(prod.available_quantity)
            unit = format_unit(prod.unit)
            badge = _expiry_badge(prod.expires_on, today).removeprefix(" · ")
            lines.append(
                f"{idx}. <b>{escape(prod.name)}</b> ({qty} {unit}) — {badge}"
            )
    else:
        lines.append("🟢 Просроченных и скоропортящихся продуктов сейчас нет!")

    return "\n".join(lines), build_expiry_inline_keyboard(expiring)


async def _build_shopping_view(
    tg_user: TgUser,
    api_client: BackendClient,
) -> tuple[str, InlineKeyboardMarkup]:
    auth = await api_client.authenticate_user(to_telegram_user(tg_user))
    items = await api_client.get_shopping_items(auth.access_token)
    lines = ["🛒 <b>Список покупок</b>\n"]
    if items:
        lines.append("Нажимайте на кнопки ниже, чтобы отмечать купленное:")
        for item in items[:15]:
            mark = "☑" if item.purchased else "☐"
            qty = format_qty(item.quantity)
            unit = format_unit(item.unit)
            name = escape(item.name)
            rendered = f"<s>{name}</s>" if item.purchased else f"<b>{name}</b>"
            lines.append(f"{mark} {rendered} — {qty} {unit}")
    else:
        lines.append("Список покупок пока пуст.")

    return "\n".join(lines), build_shopping_inline_keyboard(items)


async def _build_exchange_view(
    tg_user: TgUser,
    api_client: BackendClient,
) -> tuple[str, InlineKeyboardMarkup]:
    auth = await api_client.authenticate_user(to_telegram_user(tg_user))
    if auth.user.fridge_id is None:
        text = (
            "⇄ <b>Сделки и долги</b>\n\n"
            "Вы сейчас в персональном режиме. Вступите в общий блок соседей "
            "(кнопка <b>🏠 Мой блок</b>), чтобы одалживать и обменивать продукты."
        )
        return text, build_exchange_inline_keyboard(auth.user.id, [], [])

    deals = await api_client.get_deals(auth.access_token, limit=15)
    debts = await api_client.get_debts(auth.access_token, limit=15)
    active_deals = [d for d in deals if d.status in {"pending", "accepted"}]
    active_debts = [d for d in debts if d.status == "active"]

    lines = ["⇄ <b>Активные сделки и долги</b>"]
    if active_deals:
        lines.append("\n<b>Сделки:</b>")
        for deal in active_deals[:6]:
            kind = DEAL_TYPE_LABELS.get(deal.deal_type, deal.deal_type)
            st = DEAL_STATUS_LABELS.get(deal.status, deal.status)
            role = "Ваш запрос" if deal.initiator_id == auth.user.id else "Входящая"
            summary = ", ".join(
                f"{escape(it.product_name)} ({format_qty(it.quantity)} "
                f"{format_unit(it.unit)})"
                for it in deal.items
            )
            lines.append(f"• №{deal.id} · {kind} ({role}) — <i>{st}</i>: {summary}")
    else:
        lines.append("\nАктивных сделок нет.")

    if active_debts:
        lines.append("\n<b>Долги:</b>")
        for debt in active_debts[:6]:
            who = "Вы должны" if debt.debtor_id == auth.user.id else "Вам должны"
            rem = format_qty(debt.remaining_quantity)
            orig = format_qty(debt.original_quantity)
            unit = format_unit(debt.unit)
            lines.append(
                f"• <b>{escape(debt.product_name)}</b> — {who}: "
                f"{rem} из {orig} {unit}"
            )
    else:
        lines.append("Активных задолженностей нет.")

    kb = build_exchange_inline_keyboard(auth.user.id, active_deals, active_debts)
    return "\n".join(lines), kb


async def _build_block_view(
    tg_user: TgUser,
    api_client: BackendClient,
    bot_username: str = "neimark_fridge_bot",
) -> tuple[str, InlineKeyboardMarkup]:
    auth = await api_client.authenticate_user(to_telegram_user(tg_user))
    fridge = await api_client.get_current_fridge(auth.access_token)
    if fridge is None:
        text = (
            "🏠 <b>Мой блок</b>\n\n"
            "Активен <b>персональный режим</b> — все продукты видны только вам.\n\n"
            "Выберите действие кнопками ниже:\n"
            "• <b>Создать блок кампуса</b> — для этажа или секции\n"
            "• <b>Войти по коду соседа</b> — по инвайт-коду или ссылке"
        )
        return text, build_block_inline_keyboard(has_fridge=False)

    members = await api_client.get_fridge_members(auth.access_token)
    invite = await api_client.get_fridge_invite(auth.access_token)
    deep_link = f"https://t.me/{bot_username}?start=invite_{invite.code}"
    lines = [
        f"🏠 <b>{escape(fridge.name)}</b>",
        f"Ваша комната: <b>{escape(auth.user.room or 'не указана')}</b>",
        f"Инвайт-код: <code>{escape(invite.code)}</code>",
        f"Ссылка-инвайт: {escape(deep_link)}\n",
        f"<b>Участники блока ({len(members)}):</b>",
    ]
    for member in members:
        you = " (вы)" if member.id == auth.user.id else ""
        room = f" · комн. {escape(member.room)}" if member.room else ""
        lines.append(f"• {escape(member.name)}{you}{room}")
    kb = build_block_inline_keyboard(
        has_fridge=True,
        invite_code=invite.code,
        fridge_name=fridge.name,
        bot_username=bot_username,
    )
    return "\n".join(lines), kb


async def _build_recipe_view(
    tg_user: TgUser,
    api_client: BackendClient,
) -> tuple[str, InlineKeyboardMarkup]:
    auth = await api_client.authenticate_user(to_telegram_user(tg_user))
    recipe = await api_client.generate_recipe(
        auth.access_token,
        RecipeRequest(
            servings=2,
            max_cooking_minutes=40,
            prioritize_expiring=True,
            allow_neighbor_products=auth.user.fridge_id is not None,
            allow_extra_purchases=True,
        ),
    )
    status_icons = {
        "own": "✅",
        "neighbor_request": "🏘 у соседа",
        "purchase": "🛒 докупить",
    }
    lines = [
        f"🍳 <b>{escape(recipe.title)}</b>",
        f"⏱ {recipe.cooking_minutes} мин · 🍽 {recipe.servings} порц.\n",
        "<b>Ингредиенты:</b>",
    ]
    for ing in recipe.ingredients:
        qty = format_qty(ing.quantity)
        unit = format_unit(ing.unit)
        mark = status_icons.get(ing.status, "•")
        lines.append(f"• {escape(ing.name)} — {qty} {unit} ({mark})")

    lines.append("\n<b>Приготовление:</b>")
    for idx, step in enumerate(recipe.steps[:8], start=1):
        lines.append(f"{idx}. {escape(step)}")

    return "\n".join(lines), build_recipe_inline_keyboard()


@router.message(Command("menu"))
async def handle_menu_command(message: Message, state: FSMContext) -> None:
    """Показывает закреплённую клавиатуру разделов внизу чата."""
    await state.clear()
    await message.answer(
        "Кнопки управления холодильником открыты внизу диалога 👇",
        reply_markup=build_main_reply_keyboard(),
    )


@router.message(F.text == BTN_ADD_HELP)
async def handle_add_help_button(message: Message, state: FSMContext) -> None:
    """Подсказывает быстрые способы добавления продуктов прямо в чате."""
    await state.clear()
    await message.answer(
        "➕ <b>Быстрое добавление продуктов в чате</b>\n\n"
        "1️⃣ <b>Текстом</b> — просто напишите сообщение в свободной форме:\n"
        "<i>«Купил 1 л молока, десяток яиц и 300 г сыра до 25 декабря»</i>\n\n"
        "2️⃣ <b>По чеку</b> — отправьте сюда фото кассового чека.\n\n"
        "3️⃣ <b>По фото продуктов</b> — отправьте фото с подписью <code>фото</code>.\n\n"
        "ИИ распознает список и покажет кнопку подтверждения.",
        reply_markup=build_main_reply_keyboard(),
    )


@router.message(Command("fridge"))
@router.message(F.text == BTN_FRIDGE)
async def handle_fridge_button(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
) -> None:
    """Показывает содержимое холодильника в диалоге."""
    if message.from_user is None:
        return
    await state.clear()
    try:
        text, kb = await _build_fridge_view(message.from_user, api_client, "mine")
    except BackendAPIError as exc:
        await message.answer(f"Ошибка загрузки холодильника: {exc.detail}")
        return
    await message.answer(text, reply_markup=kb)


@router.message(Command("expiry"))
@router.message(F.text == BTN_EXPIRY)
async def handle_expiry_button(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
) -> None:
    """Показывает продукты с истекающим сроком годности."""
    if message.from_user is None:
        return
    await state.clear()
    try:
        text, kb = await _build_expiry_view(message.from_user, api_client)
    except BackendAPIError as exc:
        await message.answer(f"Ошибка проверки сроков: {exc.detail}")
        return
    await message.answer(text, reply_markup=kb)


@router.message(Command("shopping"))
@router.message(F.text == BTN_SHOPPING)
async def handle_shopping_button(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
) -> None:
    """Показывает интерактивный список покупок в чате."""
    if message.from_user is None:
        return
    await state.clear()
    try:
        text, kb = await _build_shopping_view(message.from_user, api_client)
    except BackendAPIError as exc:
        await message.answer(f"Ошибка списка покупок: {exc.detail}")
        return
    await message.answer(text, reply_markup=kb)


@router.message(Command("deals"))
@router.message(F.text == BTN_EXCHANGE)
async def handle_exchange_button(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
) -> None:
    """Показывает активные сделки и долги в чате."""
    if message.from_user is None:
        return
    await state.clear()
    try:
        text, kb = await _build_exchange_view(message.from_user, api_client)
    except BackendAPIError as exc:
        await message.answer(f"Ошибка загрузки сделок: {exc.detail}")
        return
    await message.answer(text, reply_markup=kb)


@router.message(Command("recipe"))
@router.message(F.text == BTN_RECIPE)
async def handle_recipe_button(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
) -> None:
    """Генерирует ИИ-рецепт прямо в диалоге бота."""
    if message.from_user is None:
        return
    await state.clear()
    wait_msg = await message.answer("🍳 Подбираю рецепт из ваших продуктов...")
    try:
        text, kb = await _build_recipe_view(message.from_user, api_client)
    except BackendAPIError as exc:
        await wait_msg.edit_text(f"Не удалось подобрать рецепт: {exc.detail}")
        return
    await wait_msg.edit_text(text, reply_markup=kb)


@router.message(Command("block"))
@router.message(F.text == BTN_BLOCK)
async def handle_block_button(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
    bot_username: str = "neimark_fridge_bot",
) -> None:
    """Показывает информацию о текущем блоке и инвайт-код."""
    if message.from_user is None:
        return
    await state.clear()
    try:
        text, kb = await _build_block_view(
            message.from_user, api_client, bot_username=bot_username
        )
    except BackendAPIError as exc:
        await message.answer(f"Ошибка загрузки блока: {exc.detail}")
        return
    await message.answer(text, reply_markup=kb)


@router.message(Command("join"))
async def handle_join_command(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    api_client: BackendClient,
    bot_username: str = "neimark_fridge_bot",
) -> None:
    """Вход в блок командой /join [КОД] [КОМНАТА] или запуск пошагового ввода."""
    if message.from_user is None:
        return
    raw_args = (command.args or "").strip().split(maxsplit=1)
    if not raw_args or not raw_args[0]:
        await state.set_state(BlockFlowState.joining_code)
        await message.answer(
            "🔑 <b>Вход в блок по приглашению (шаг 1 из 2)</b>\n"
            "Отправьте инвайт-код или ссылку-приглашение от соседа:",
            reply_markup=build_block_cancel_keyboard(),
        )
        return
    if len(raw_args) == 1:
        code = normalize_invite_input(raw_args[0])
        await state.set_state(BlockFlowState.joining_room)
        await state.update_data(invite_code=code)
        await message.answer(
            f"🚪 <b>Вход по коду</b> <code>{escape(code)}</code>\n"
            "Укажите номер вашей комнаты (например: <code>412Б</code>):",
            reply_markup=build_block_cancel_keyboard(),
        )
        return

    code = normalize_invite_input(raw_args[0])
    room = raw_args[1].strip()
    try:
        auth = await api_client.authenticate_user(to_telegram_user(message.from_user))
        await api_client.join_fridge(auth.access_token, code=code, room=room)
        await state.clear()
        text, kb = await _build_block_view(
            message.from_user, api_client, bot_username=bot_username
        )
    except BackendAPIError as exc:
        await message.answer(f"Не удалось вступить в блок: {exc.detail}")
        return
    await message.answer(f"✅ Вы вступили в блок!\n\n{text}", reply_markup=kb)


@router.message(BlockFlowState.creating_name, F.text & ~F.text.startswith("/"))
async def handle_block_create_name(message: Message, state: FSMContext) -> None:
    """Шаг 1 создания блока: сохраняет название и спрашивает комнату."""
    if not message.text:
        return
    block_name = message.text.strip()[:100]
    if not block_name:
        await message.answer("Введите непустое название блока:")
        return
    await state.update_data(block_name=block_name)
    await state.set_state(BlockFlowState.creating_room)
    await message.answer(
        f"🚪 <b>Блок «{escape(block_name)}» (шаг 2 из 2)</b>\n"
        "Укажите номер вашей комнаты (например: <code>412</code>):",
        reply_markup=build_block_cancel_keyboard(),
    )


@router.message(BlockFlowState.creating_room, F.text & ~F.text.startswith("/"))
async def handle_block_create_room(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
    bot_username: str = "neimark_fridge_bot",
) -> None:
    """Шаг 2 создания блока: создаёт холодильник и показывает инвайт."""
    if message.from_user is None or not message.text:
        return
    room = message.text.strip()[:20]
    data = await state.get_data()
    block_name = str(data.get("block_name") or "").strip()
    if not block_name or not room:
        await state.clear()
        await message.answer("Данные устарели, попробуйте снова через «🏠 Мой блок».")
        return
    try:
        auth = await api_client.authenticate_user(to_telegram_user(message.from_user))
        await api_client.create_fridge(auth.access_token, name=block_name, room=room)
        await state.clear()
        text, kb = await _build_block_view(
            message.from_user, api_client, bot_username=bot_username
        )
    except BackendAPIError as exc:
        await state.clear()
        await message.answer(f"Не удалось создать блок: {exc.detail}")
        return
    await message.answer(
        f"🎉 <b>Блок создан!</b> Перешлите инвайт соседям:\n\n{text}",
        reply_markup=kb,
    )


@router.message(BlockFlowState.joining_code, F.text & ~F.text.startswith("/"))
async def handle_block_join_code(message: Message, state: FSMContext) -> None:
    """Шаг 1 входа по инвайту: принимает код или ссылку и спрашивает комнату."""
    if not message.text:
        return
    code = normalize_invite_input(message.text)
    if not code or len(code) > 64:
        await message.answer(
            "Код некорректен. Отправьте инвайт-код соседа ещё раз:",
            reply_markup=build_block_cancel_keyboard(),
        )
        return
    await state.update_data(invite_code=code)
    await state.set_state(BlockFlowState.joining_room)
    await message.answer(
        f"🚪 <b>Код:</b> <code>{escape(code)}</code> <b>(шаг 2 из 2)</b>\n"
        "Укажите номер вашей комнаты (например: <code>412Б</code>):",
        reply_markup=build_block_cancel_keyboard(),
    )


@router.message(BlockFlowState.joining_room, F.text & ~F.text.startswith("/"))
async def handle_block_join_room(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
    bot_username: str = "neimark_fridge_bot",
) -> None:
    """Шаг 2 входа по инвайту: подключает пользователя к блоку с указанной комнатой."""
    if message.from_user is None or not message.text:
        return
    room = message.text.strip()[:20]
    data = await state.get_data()
    code = str(data.get("invite_code") or "").strip()
    if not code or not room:
        await state.clear()
        await message.answer("Данные устарели, откройте «🏠 Мой блок».")
        return
    try:
        auth = await api_client.authenticate_user(to_telegram_user(message.from_user))
        await api_client.join_fridge(auth.access_token, code=code, room=room)
        await state.clear()
        text, kb = await _build_block_view(
            message.from_user, api_client, bot_username=bot_username
        )
    except BackendAPIError as exc:
        if exc.status_code == 404:
            await state.set_state(BlockFlowState.joining_code)
            await message.answer(
                f"❌ {exc.detail}. Проверьте инвайт-код и отправьте его ещё раз:",
                reply_markup=build_block_cancel_keyboard(),
            )
            return
        await state.clear()
        await message.answer(f"Не удалось войти в блок: {exc.detail}")
        return
    await message.answer(
        f"✅ <b>Вы присоединились к блоку!</b>\n\n{text}",
        reply_markup=kb,
    )


@router.message(BlockFlowState.editing_room, F.text & ~F.text.startswith("/"))
async def handle_block_edit_room(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
    bot_username: str = "neimark_fridge_bot",
) -> None:
    """Сохраняет новый номер комнаты участника блока."""
    if message.from_user is None or not message.text:
        return
    room = message.text.strip()[:20]
    if not room:
        await message.answer("Введите номер комнаты:")
        return
    try:
        auth = await api_client.authenticate_user(to_telegram_user(message.from_user))
        await api_client.update_room(auth.access_token, room=room)
        await state.clear()
        text, kb = await _build_block_view(
            message.from_user, api_client, bot_username=bot_username
        )
    except BackendAPIError as exc:
        await state.clear()
        await message.answer(f"Не удалось обновить комнату: {exc.detail}")
        return
    await message.answer(f"✅ Комната обновлена!\n\n{text}", reply_markup=kb)


@router.callback_query(F.data.startswith("menu:"))
async def handle_menu_callbacks(
    callback: CallbackQuery,
    state: FSMContext,
    api_client: BackendClient,
    bot_username: str = "neimark_fridge_bot",
) -> None:
    """Обрабатывает переключение экранов через inline-кнопки в чате."""
    if not callback.data:
        return
    await state.clear()
    parts = callback.data.split(":")
    section = parts[1] if len(parts) > 1 else ""

    try:
        if section == "fridge":
            scope_arg: Literal["mine", "block"] = (
                "block" if len(parts) > 2 and parts[2] == "block" else "mine"
            )
            text, kb = await _build_fridge_view(
                callback.from_user, api_client, scope_arg
            )
            await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer()
            return

        if section == "consume_list":
            auth = await api_client.authenticate_user(
                to_telegram_user(callback.from_user)
            )
            products = await api_client.get_products(
                auth.access_token, scope="mine", limit=20
            )
            if not products:
                await callback.answer("В холодильнике нет продуктов", show_alert=True)
                return
            await _safe_edit(
                callback,
                "➖ <b>Быстрое списание</b>\n"
                "Выберите продукт ниже (−1 шт для штучных или полное списание):",
                reply_markup=build_consume_picker_keyboard(products),
            )
            await callback.answer()
            return

        if section == "expiry":
            text, kb = await _build_expiry_view(callback.from_user, api_client)
            await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer()
            return

        if section == "shopping":
            text, kb = await _build_shopping_view(callback.from_user, api_client)
            await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer()
            return

        if section == "exchange":
            text, kb = await _build_exchange_view(callback.from_user, api_client)
            await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer()
            return

        if section == "block":
            text, kb = await _build_block_view(
                callback.from_user, api_client, bot_username=bot_username
            )
            await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer()
            return

        if section == "recipe":
            await callback.answer("Подбираю рецепт через GigaChat...")
            await _safe_edit(callback, "🍳 Подбираю рецепт из ваших продуктов...")
            text, kb = await _build_recipe_view(callback.from_user, api_client)
            await _safe_edit(callback, text, reply_markup=kb)
            return
    except BackendAPIError as exc:
        await callback.answer(exc.detail, show_alert=True)
        return

    await callback.answer()


@router.callback_query(F.data.startswith("block:"))
async def handle_block_callbacks(
    callback: CallbackQuery,
    state: FSMContext,
    api_client: BackendClient,
    bot_username: str = "neimark_fridge_bot",
) -> None:
    """Пошаговое создание блока, вход по инвайту, смена комнаты и выход."""
    if not callback.data:
        return
    parts = callback.data.split(":", maxsplit=2)
    action = parts[1] if len(parts) > 1 else ""

    try:
        if action == "cancel":
            await state.clear()
            text, kb = await _build_block_view(
                callback.from_user, api_client, bot_username=bot_username
            )
            await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer("Отменено")
            return

        if action == "create_start":
            await state.set_state(BlockFlowState.creating_name)
            await _safe_edit(
                callback,
                "🏢 <b>Создание блока кампуса (шаг 1 из 2)</b>\n\n"
                "Отправьте название блока или этажа\n"
                "(например: <code>Корпус 4 · Блок Б</code>):",
                reply_markup=build_block_cancel_keyboard(),
            )
            await callback.answer()
            return

        if action == "join_start":
            await state.set_state(BlockFlowState.joining_code)
            await _safe_edit(
                callback,
                "🔑 <b>Вход по коду соседа (шаг 1 из 2)</b>\n\n"
                "Отправьте инвайт-код или ссылку-приглашение от соседа:",
                reply_markup=build_block_cancel_keyboard(),
            )
            await callback.answer()
            return

        if action == "jp" and len(parts) == 3:
            code = normalize_invite_input(parts[2])
            await state.set_state(BlockFlowState.joining_room)
            await state.update_data(invite_code=code)
            await _safe_edit(
                callback,
                f"🚪 <b>Вход в блок по коду</b> <code>{escape(code)}</code>\n\n"
                "Укажите номер вашей комнаты (например: <code>412Б</code>):",
                reply_markup=build_block_cancel_keyboard(),
            )
            await callback.answer()
            return

        if action == "edit_room":
            await state.set_state(BlockFlowState.editing_room)
            await _safe_edit(
                callback,
                "🚪 <b>Смена номера комнаты</b>\n\n"
                "Отправьте новый номер комнаты (например: <code>405А</code>):",
                reply_markup=build_block_cancel_keyboard(),
            )
            await callback.answer()
            return

        if action == "leave_preview":
            auth = await api_client.authenticate_user(
                to_telegram_user(callback.from_user)
            )
            preview = await api_client.get_leave_preview(auth.access_token)
            await _safe_edit(
                callback,
                "⚠️ <b>Подтверждение выхода из блока</b>\n\n"
                f"Будет отменено активных сделок: <b>{len(preview.deals)}</b>\n"
                f"Аннулировано активных долгов: <b>{len(preview.debts)}</b>\n\n"
                "Ваши продукты сохранятся у вас в персональном приватном режиме.",
                reply_markup=build_block_leave_confirm_keyboard(),
            )
            await callback.answer()
            return

        if action == "leave_confirm":
            auth = await api_client.authenticate_user(
                to_telegram_user(callback.from_user)
            )
            preview = await api_client.get_leave_preview(auth.access_token)
            res = await api_client.leave_fridge(auth.access_token, preview)
            text, kb = await _build_block_view(
                callback.from_user, api_client, bot_username=bot_username
            )
            await _safe_edit(
                callback,
                f"ℹ️ {escape(res.message)}\n\n{text}",
                reply_markup=kb,
            )
            await callback.answer("Вы вышли из блока")
            return
    except BackendAPIError as exc:
        await callback.answer(exc.detail, show_alert=True)
        return

    await callback.answer()


@router.callback_query(F.data.startswith("prod:"))
async def handle_product_quick_consume(
    callback: CallbackQuery,
    api_client: BackendClient,
) -> None:
    """Быстрое списание продукта по нажатию inline-кнопки в чате."""
    if not callback.data:
        return
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Некорректная команда", show_alert=True)
        return

    mode_key = parts[1]
    try:
        product_id = int(parts[2])
    except ValueError:
        await callback.answer("Некорректный ID продукта", show_alert=True)
        return

    try:
        auth = await api_client.authenticate_user(to_telegram_user(callback.from_user))
        if mode_key == "qconsume":
            products = await api_client.get_products(
                auth.access_token, scope="mine", limit=50
            )
            target = next((p for p in products if p.id == product_id), None)
            is_last = target is not None and target.available_quantity <= 1
            consume_req = (
                ProductConsume(mode="full", reason="consumed")
                if is_last
                else ProductConsume(
                    mode="partial", quantity=Decimal("1"), reason="consumed"
                )
            )
            await api_client.consume_product(
                auth.access_token, product_id, consume_req, uuid4()
            )
            toast = "Списано −1 шт"
            updated_list = await api_client.get_products(
                auth.access_token, scope="mine", limit=20
            )
            if updated_list:
                await _safe_edit(
                    callback,
                    "➖ <b>Быстрое списание</b>\nВыберите продукт ниже:",
                    reply_markup=build_consume_picker_keyboard(updated_list),
                )
            else:
                text, kb = await _build_fridge_view(
                    callback.from_user, api_client, "mine"
                )
                await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer(toast)
            return

        reason: Literal["consumed", "discarded"] = (
            "discarded" if mode_key == "discard" else "consumed"
        )
        await api_client.consume_product(
            auth.access_token,
            product_id,
            ProductConsume(mode="full", reason=reason),
            uuid4(),
        )
        if mode_key == "discard":
            text, kb = await _build_expiry_view(callback.from_user, api_client)
        else:
            text, kb = await _build_fridge_view(callback.from_user, api_client, "mine")
        await _safe_edit(callback, text, reply_markup=kb)
        await callback.answer("Продукт списан")
    except BackendAPIError as exc:
        await callback.answer(exc.detail, show_alert=True)


@router.callback_query(F.data.startswith("shop:"))
async def handle_shopping_callbacks(
    callback: CallbackQuery,
    api_client: BackendClient,
) -> None:
    """Переключение позиций и перенос покупок в холодильник прямо из чата."""
    if not callback.data:
        return
    parts = callback.data.split(":")
    action = parts[1] if len(parts) > 1 else ""

    try:
        auth = await api_client.authenticate_user(to_telegram_user(callback.from_user))
        if action == "toggle" and len(parts) == 4:
            item_id = int(parts[2])
            purchased = parts[3] == "1"
            await api_client.toggle_shopping_item(
                auth.access_token, item_id, purchased=purchased
            )
            text, kb = await _build_shopping_view(callback.from_user, api_client)
            await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer("Отмечено ✓" if purchased else "Снята отметка")
            return

        if action == "transfer":
            bought = await api_client.get_shopping_items(
                auth.access_token, purchased=True
            )
            if not bought:
                await callback.answer("Нет отмеченных позиций", show_alert=True)
                return
            transfer_items = [
                ShoppingTransferItem(item_id=it.id, quantity=it.quantity)
                for it in bought
            ]
            moved = await api_client.transfer_shopping_items(
                auth.access_token, transfer_items
            )
            text, kb = await _build_shopping_view(callback.from_user, api_client)
            await _safe_edit(callback, text, reply_markup=kb)
            await callback.answer(f"Перенесено в холодильник: {len(moved)} шт.")
            return
    except (BackendAPIError, ValueError) as exc:
        detail = exc.detail if isinstance(exc, BackendAPIError) else str(exc)
        await callback.answer(detail, show_alert=True)
        return

    await callback.answer()
