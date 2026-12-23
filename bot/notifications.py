import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from bot.api_client import BackendAPIError, BackendClient
from bot.keyboards import build_notification_keyboard

logger = logging.getLogger(__name__)


async def deliver_pending_notifications(
    bot: Bot,
    api_client: BackendClient,
    *,
    limit: int = 20,
    mini_app_url: str = "",
) -> int:
    """Забирает очередь уведомлений с бэкенда, отправляет в Telegram и подтверждает."""
    notifications = await api_client.claim_notifications(limit=limit)
    delivered_count = 0

    for item in notifications:
        keyboard = build_notification_keyboard(
            item.event_type,
            item.entity_id,
            request_id=item.request_id,
            mini_app_url=mini_app_url,
        )
        try:
            await bot.send_message(
                chat_id=item.telegram_id,
                text=item.message,
                reply_markup=keyboard,
            )
        except TelegramAPIError:
            logger.exception(
                "Не удалось отправить уведомление %s пользователю %s",
                item.id,
                item.telegram_id,
            )
            continue

        try:
            await api_client.confirm_notification(item.id, item.delivery_token)
            delivered_count += 1
        except BackendAPIError:
            logger.exception(
                "Не удалось подтвердить доставку уведомления %s",
                item.id,
            )

    return delivered_count


async def notification_poll_loop(
    bot: Bot,
    api_client: BackendClient,
    *,
    poll_interval: float = 5.0,
    batch_limit: int = 20,
    mini_app_url: str = "",
) -> None:
    """Бесконечный цикл фоновой доставки уведомлений."""
    while True:
        try:
            await deliver_pending_notifications(
                bot,
                api_client,
                limit=batch_limit,
                mini_app_url=mini_app_url,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ошибка в цикле доставки уведомлений")
        await asyncio.sleep(poll_interval)


async def expiry_check_loop(
    api_client: BackendClient,
    *,
    check_interval: float = 3600.0,
) -> None:
    """Периодически запускает проверку истекающих сроков годности на бэкенде."""
    while True:
        try:
            await api_client.check_expiry()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ошибка при запуске проверки сроков годности")
        await asyncio.sleep(check_interval)
