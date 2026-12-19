import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from bot.api_client import BackendClient
from bot.config import BotSettings, bot_settings
from bot.handlers import build_root_router
from bot.notifications import expiry_check_loop, notification_poll_loop

logger = logging.getLogger(__name__)


def create_dispatcher(
    api_client: BackendClient,
    mini_app_url: str,
) -> Dispatcher:
    """Создаёт и настраивает Dispatcher Aiogram."""
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher["api_client"] = api_client
    dispatcher["mini_app_url"] = mini_app_url
    dispatcher.include_router(build_root_router())
    return dispatcher


async def run_bot(settings: BotSettings = bot_settings) -> None:
    """Запускает Telegram-бота и фоновые задачи доставки уведомлений."""
    token = settings.bot_token.get_secret_value().strip()
    if not token:
        raise RuntimeError("BOT_TOKEN не задан в переменных окружения")

    api_client = BackendClient(
        base_url=settings.backend_base_url,
        bot_api_secret=settings.bot_api_secret.get_secret_value(),
        timeout=settings.request_timeout,
    )
    bot = Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = create_dispatcher(api_client, settings.mini_app_url)

    poll_task = asyncio.create_task(
        notification_poll_loop(
            bot,
            api_client,
            poll_interval=settings.notification_poll_interval,
            batch_limit=settings.notification_batch_limit,
            mini_app_url=settings.mini_app_url,
        )
    )
    expiry_task = asyncio.create_task(
        expiry_check_loop(
            api_client,
            check_interval=settings.expiry_check_interval,
        )
    )

    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Запуск и главное меню"),
                BotCommand(command="menu", description="Показать кнопки внизу чата"),
                BotCommand(command="fridge", description="Мои продукты"),
                BotCommand(command="expiry", description="Сроки годности"),
                BotCommand(command="shopping", description="Список покупок"),
                BotCommand(command="deals", description="Сделки и долги"),
                BotCommand(command="recipe", description="Подобрать ИИ-рецепт"),
                BotCommand(command="block", description="Мой блок и инвайт-код"),
                BotCommand(command="help", description="Справка по командам"),
            ]
        )
        logger.info("Запуск Telegram-бота НЕЙМАРК Холодильник...")
        await dispatcher.start_polling(bot)
    finally:
        poll_task.cancel()
        expiry_task.cancel()
        await asyncio.gather(poll_task, expiry_task, return_exceptions=True)
        await api_client.close()
        await bot.session.close()


def main() -> None:
    """Точка входа для запуска бота из CLI."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
