from collections.abc import Sequence
from typing import Literal
from urllib.parse import quote

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    WebAppInfo,
)

from backend.modules.deals.schemas import DealRead
from backend.modules.debts.schemas import DebtRead
from backend.modules.notifications.schemas import NotificationType
from backend.modules.products.schemas import ProductRead
from backend.modules.shopping.schemas import ShoppingItemRead
from bot.formatting import format_qty, format_unit

BTN_FRIDGE = "🧊 Холодильник"
BTN_EXPIRY = "⏳ Сроки годности"
BTN_SHOPPING = "🛒 Список покупок"
BTN_EXCHANGE = "⇄ Сделки и долги"
BTN_RECIPE = "🍳 ИИ-рецепт"
BTN_BLOCK = "🏠 Мой блок"
BTN_ADD_HELP = "➕ Добавить продукты"

MENU_BUTTON_TEXTS: frozenset[str] = frozenset(
    {
        BTN_FRIDGE,
        BTN_EXPIRY,
        BTN_SHOPPING,
        BTN_EXCHANGE,
        BTN_RECIPE,
        BTN_BLOCK,
        BTN_ADD_HELP,
    }
)


def build_public_app_link(
    mini_app_url: str, invite_code: str | None = None
) -> str | None:
    url = mini_app_url.strip()
    if not url:
        return None
    if invite_code:
        sep = "&" if "?" in url else "?"
        param = "startapp=invite_" if url.startswith("https://t.me/") else "invite="
        url = f"{url}{sep}{param}{quote(invite_code, safe='')}"
    return url


def _app_button(url: str, text: str) -> InlineKeyboardButton:
    if url.startswith("https://t.me/"):
        return InlineKeyboardButton(text=text, url=url)
    return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=url))


def build_main_reply_keyboard() -> ReplyKeyboardMarkup:
    """Создаёт постоянное нижнее меню кнопок в диалоге бота."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_FRIDGE), KeyboardButton(text=BTN_EXPIRY)],
            [KeyboardButton(text=BTN_SHOPPING), KeyboardButton(text=BTN_EXCHANGE)],
            [KeyboardButton(text=BTN_RECIPE), KeyboardButton(text=BTN_BLOCK)],
            [KeyboardButton(text=BTN_ADD_HELP)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Напишите покупки или выберите кнопку 👇",
    )


def build_mini_app_keyboard(
    mini_app_url: str,
    invite_code: str | None = None,
) -> InlineKeyboardMarkup | None:
    """Создаёт кнопку открытия Telegram Mini App."""
    url = build_public_app_link(mini_app_url, invite_code=invite_code)
    if not url or not url.startswith("https://"):
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[_app_button(url, "Открыть холодильник НЕЙМАРК")]]
    )


def build_start_inline_keyboard(
    mini_app_url: str,
    invite_code: str | None = None,
    has_fridge: bool = False,
) -> InlineKeyboardMarkup:
    """Создаёт inline-панель быстрых разделов под приветственным сообщением."""
    rows: list[list[InlineKeyboardButton]] = []
    url = build_public_app_link(mini_app_url, invite_code=invite_code)
    if url and url.startswith("https://"):
        rows.append([_app_button(url, "Открыть холодильник НЕЙМАРК")])
    if invite_code and not has_fridge and len(invite_code.encode("utf-8")) <= 48:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔑 Вступить в блок по приглашению",
                    callback_data=f"block:jp:{invite_code}",
                )
            ]
        )
    elif not has_fridge:
        rows.append(
            [
                InlineKeyboardButton(
                    text="➕ Создать блок", callback_data="block:create_start"
                ),
                InlineKeyboardButton(
                    text="🔑 Войти по коду", callback_data="block:join_start"
                ),
            ]
        )
    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="🧊 Холодильник", callback_data="menu:fridge:mine"
                ),
                InlineKeyboardButton(text="⏳ Сроки", callback_data="menu:expiry"),
            ],
            [
                InlineKeyboardButton(text="🛒 Покупки", callback_data="menu:shopping"),
                InlineKeyboardButton(
                    text="⇄ Сделки и долги", callback_data="menu:exchange"
                ),
            ],
            [
                InlineKeyboardButton(text="🍳 ИИ-рецепт", callback_data="menu:recipe"),
                InlineKeyboardButton(text="🏠 Мой блок", callback_data="menu:block"),
            ],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_draft_confirm_keyboard(
    has_valid_items: bool, draft_id: str
) -> InlineKeyboardMarkup:
    """Создаёт клавиатуру подтверждения распознанных черновиков продуктов."""
    rows: list[list[InlineKeyboardButton]] = []
    if has_valid_items:
        rows.append(
            [
                InlineKeyboardButton(
                    text="✅ Добавить в холодильник",
                    callback_data=f"draft:confirm:{draft_id}",
                ),
                InlineKeyboardButton(
                    text="Отмена",
                    callback_data=f"draft:cancel:{draft_id}",
                ),
            ]
        )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Отмена",
                    callback_data=f"draft:cancel:{draft_id}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_post_add_keyboard() -> InlineKeyboardMarkup:
    """Кнопки перехода после успешного добавления продуктов в чате."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🧊 Открыть холодильник", callback_data="menu:fridge:mine"
                ),
                InlineKeyboardButton(
                    text="⏳ Сроки годности", callback_data="menu:expiry"
                ),
            ]
        ]
    )


def build_fridge_inline_keyboard(
    *,
    scope: Literal["mine", "block"],
    has_fridge: bool,
    has_own_products: bool,
) -> InlineKeyboardMarkup:
    """Кнопки управления списком продуктов прямо в диалоге бота."""
    rows: list[list[InlineKeyboardButton]] = []
    if has_fridge:
        mine_prefix = "• " if scope == "mine" else ""
        block_prefix = "• " if scope == "block" else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mine_prefix}📦 Мои продукты",
                    callback_data="menu:fridge:mine",
                ),
                InlineKeyboardButton(
                    text=f"{block_prefix}🏘 Общие блока",
                    callback_data="menu:fridge:block",
                ),
            ]
        )
    if scope == "mine" and has_own_products:
        rows.append(
            [
                InlineKeyboardButton(
                    text="➖ Быстрое списание продукта",
                    callback_data="menu:consume_list",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="🍳 ИИ-рецепт", callback_data="menu:recipe"),
            InlineKeyboardButton(
                text="🔄 Обновить", callback_data=f"menu:fridge:{scope}"
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_consume_picker_keyboard(
    products: Sequence[ProductRead],
) -> InlineKeyboardMarkup:
    """Кнопки быстрого списания конкретных продуктов в чате."""
    rows: list[list[InlineKeyboardButton]] = []
    for prod in [p for p in products if p.available_quantity > 0][:8]:
        qty = format_qty(prod.available_quantity)
        unit = format_unit(prod.unit)
        short_name = prod.name[:24]
        if prod.unit == "pcs" and prod.available_quantity >= 1:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"−1 шт · {short_name} (ост. {qty} {unit})",
                        callback_data=f"prod:qconsume:{prod.id}",
                    )
                ]
            )
        else:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"✓ Списать доступное · {short_name} ({qty} {unit})",
                        callback_data=f"prod:fconsume:{prod.id}",
                    )
                ]
            )
    rows.append(
        [
            InlineKeyboardButton(
                text="← Назад к холодильнику",
                callback_data="menu:fridge:mine",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_expiry_inline_keyboard(
    expiring: Sequence[ProductRead],
) -> InlineKeyboardMarkup:
    """Кнопки для контроля истекающих продуктов."""
    rows: list[list[InlineKeyboardButton]] = []
    for prod in expiring[:4]:
        short_name = prod.name[:24]
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"🗑 Списать: {short_name}",
                    callback_data=f"prod:discard:{prod.id}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🍳 Рецепт по срокам", callback_data="menu:recipe"
            ),
            InlineKeyboardButton(text="🔄 Обновить", callback_data="menu:expiry"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_shopping_inline_keyboard(
    items: Sequence[ShoppingItemRead],
) -> InlineKeyboardMarkup:
    """Интерактивный чеклист покупок прямо в сообщении бота."""
    rows: list[list[InlineKeyboardButton]] = []
    for item in items[:8]:
        mark = "☑" if item.purchased else "☐"
        next_flag = 0 if item.purchased else 1
        qty = format_qty(item.quantity)
        unit = format_unit(item.unit)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark} {item.name[:26]} · {qty} {unit}",
                    callback_data=f"shop:toggle:{item.id}:{next_flag}",
                )
            ]
        )
    purchased_count = sum(1 for item in items if item.purchased)
    if purchased_count > 0:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📥 Перенести купленное в холодильник ({purchased_count})",
                    callback_data="shop:transfer",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data="menu:shopping"),
            InlineKeyboardButton(
                text="🧊 Холодильник", callback_data="menu:fridge:mine"
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_exchange_inline_keyboard(
    user_id: int,
    deals: Sequence[DealRead],
    debts: Sequence[DebtRead],
) -> InlineKeyboardMarkup:
    """Кнопки быстрых действий по активным сделкам и долгам в боте."""
    rows: list[list[InlineKeyboardButton]] = []
    for deal in deals[:4]:
        if deal.status == "pending" and deal.recipient_id == user_id:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"✅ Принять №{deal.id}",
                        callback_data=f"deal:accept:{deal.id}",
                    ),
                    InlineKeyboardButton(
                        text=f"❌ Отклонить №{deal.id}",
                        callback_data=f"deal:reject:{deal.id}",
                    ),
                ]
            )
        elif deal.status == "accepted":
            already_confirmed = (
                deal.initiator_id == user_id and deal.initiator_confirmed
            ) or (deal.recipient_id == user_id and deal.recipient_confirmed)
            if not already_confirmed:
                rows.append(
                    [
                        InlineKeyboardButton(
                            text=f"🤝 Подтвердить передачу №{deal.id}",
                            callback_data=f"deal:confirm:{deal.id}",
                        )
                    ]
                )

    for debt in debts[:3]:
        if debt.status == "active" and debt.debtor_id == user_id:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"↩️ Вернул долг: {debt.product_name[:22]}",
                        callback_data=f"debt_req:send:{debt.id}",
                    )
                ]
            )

    rows.append(
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data="menu:exchange"),
            InlineKeyboardButton(
                text="🧊 Холодильник", callback_data="menu:fridge:mine"
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_recipe_inline_keyboard() -> InlineKeyboardMarkup:
    """Кнопки под сгенерированным ИИ-рецептом."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Другой рецепт", callback_data="menu:recipe"
                ),
                InlineKeyboardButton(
                    text="🧊 Холодильник", callback_data="menu:fridge:mine"
                ),
            ]
        ]
    )


def build_block_inline_keyboard(
    *,
    has_fridge: bool = True,
    invite_code: str | None = None,
    fridge_name: str | None = None,
    bot_username: str = "neimark_fridge_bot",
) -> InlineKeyboardMarkup:
    """Кнопки управления блоком, инвайтом и комнатой (как в Mini App)."""
    if not has_fridge:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="➕ Создать блок кампуса",
                        callback_data="block:create_start",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="🔑 Войти по коду соседа",
                        callback_data="block:join_start",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="🔄 Обновить",
                        callback_data="menu:block",
                    )
                ],
            ]
        )

    rows: list[list[InlineKeyboardButton]] = []
    if invite_code:
        deep_link = f"https://t.me/{bot_username}?start=invite_{invite_code}"
        label = f"Присоединяйся к холодильнику «{fridge_name or 'НЕЙМАРК'}»!"
        share_url = (
            f"https://t.me/share/url?url={quote(deep_link)}"
            f"&text={quote(label)}"
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text="📤 Отправить приглашение соседу",
                    url=share_url,
                )
            ]
        )
    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="🚪 Сменить комнату", callback_data="block:edit_room"
                ),
                InlineKeyboardButton(
                    text="🏘 Общие продукты", callback_data="menu:fridge:block"
                ),
            ],
            [
                InlineKeyboardButton(text="🔄 Обновить", callback_data="menu:block"),
                InlineKeyboardButton(
                    text="🏃 Выйти из блока", callback_data="block:leave_preview"
                ),
            ],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_block_cancel_keyboard() -> InlineKeyboardMarkup:
    """Кнопка отмены пошагового ввода блока или комнаты."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✕ Отмена",
                    callback_data="block:cancel",
                )
            ]
        ]
    )


def build_block_leave_confirm_keyboard() -> InlineKeyboardMarkup:
    """Кнопки подтверждения или отмены выхода из общего блока."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚠️ Да, выйти из блока",
                    callback_data="block:leave_confirm",
                ),
                InlineKeyboardButton(
                    text="← Отмена",
                    callback_data="menu:block",
                ),
            ]
        ]
    )


def build_notification_keyboard(
    event_type: NotificationType,
    entity_id: int,
    mini_app_url: str = "",
    *,
    request_id: int | None = None,
) -> InlineKeyboardMarkup | None:
    """Создаёт быстрые inline-действия для уведомления."""
    rows: list[list[InlineKeyboardButton]] = []
    if event_type == "deal.requested":
        rows.append(
            [
                InlineKeyboardButton(
                    text="Принять",
                    callback_data=f"deal:accept:{entity_id}",
                ),
                InlineKeyboardButton(
                    text="Отклонить",
                    callback_data=f"deal:reject:{entity_id}",
                ),
            ]
        )
    elif event_type == "debt.return_requested" and request_id is not None:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Подтвердить возврат",
                    callback_data=f"debt_return:confirm:{entity_id}:{request_id}",
                ),
                InlineKeyboardButton(
                    text="Отклонить",
                    callback_data=f"debt_return:reject:{entity_id}:{request_id}",
                ),
            ]
        )

    url = build_public_app_link(mini_app_url)
    if url and url.startswith("https://"):
        rows.append(
            [
                _app_button(url, "Открыть Mini App")
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
