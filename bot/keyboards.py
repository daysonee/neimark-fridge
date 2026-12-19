from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from backend.modules.notifications.schemas import NotificationType


def build_mini_app_keyboard(
    mini_app_url: str,
    invite_code: str | None = None,
) -> InlineKeyboardMarkup | None:
    """Создаёт кнопку открытия Telegram Mini App."""
    url = mini_app_url.strip()
    if not url.startswith("https://"):
        return None
    if invite_code:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}invite={invite_code}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Открыть холодильник НЕЙМАРК",
                    web_app=WebAppInfo(url=url),
                )
            ]
        ]
    )


def build_draft_confirm_keyboard(has_valid_items: bool) -> InlineKeyboardMarkup:
    """Создаёт клавиатуру подтверждения распознанных черновиков продуктов."""
    rows: list[list[InlineKeyboardButton]] = []
    if has_valid_items:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Добавить в холодильник",
                    callback_data="draft:confirm",
                ),
                InlineKeyboardButton(
                    text="Отмена",
                    callback_data="draft:cancel",
                ),
            ]
        )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Отмена",
                    callback_data="draft:cancel",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_notification_keyboard(
    event_type: NotificationType,
    entity_id: int,
    mini_app_url: str = "",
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
    elif event_type == "debt.return_requested":
        rows.append(
            [
                InlineKeyboardButton(
                    text="Подтвердить возврат",
                    callback_data=f"debt_return:confirm:{entity_id}",
                ),
                InlineKeyboardButton(
                    text="Отклонить",
                    callback_data=f"debt_return:reject:{entity_id}",
                ),
            ]
        )

    url = mini_app_url.strip()
    if url.startswith("https://"):
        rows.append(
            [
                InlineKeyboardButton(
                    text="Открыть Mini App",
                    web_app=WebAppInfo(url=url),
                )
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
