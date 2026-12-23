import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from aiogram.types import BotCommand

from bot.api_client import BackendClient
from bot.config import BotSettings, bot_settings
from bot.handlers import build_root_router
from bot.notifications import expiry_check_loop, notification_poll_loop

logger = logging.getLogger(__name__)


def create_dispatcher(
    api_client: BackendClient,
    mini_app_url: str,
    bot_username: str = "neimark_fridge_bot",
) -> Dispatcher:
    """Создаёт и настраивает Dispatcher Aiogram."""
    dispatcher = Dispatcher(
        storage=MemoryStorage(), events_isolation=SimpleEventIsolation()
    )
    dispatcher["api_client"] = api_client
    dispatcher["mini_app_url"] = mini_app_url
    dispatcher["bot_username"] = bot_username
    dispatcher.include_router(build_root_router())
    return dispatcher


def build_bot_descriptions(mini_app_url: str) -> tuple[str, str]:
    """Формирует полное и краткое описание профиля бота со ссылкой на Mini App."""
    app_url = mini_app_url.strip()
    url_block = f"\n\n🌐 Mini App: {app_url}" if app_url else ""
    description = (
        "НЕЙМАРК · Виртуальный холодильник ИТ-Кампуса.\n"
        "Учёт продуктов, контроль сроков годности, общие блоки и комнаты по инвайту, "
        f"обмен и долги с соседями, списки покупок и ИИ-рецепты GigaChat.{url_block}"
    )[:512]
    short_suffix = f" · Mini App: {app_url}" if app_url else ""
    short_description = (
        f"Виртуальный холодильник кампуса НЕЙМАРК{short_suffix}"
    )[:120]
    return description, short_description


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
        me = await bot.get_me()
        if me.username:
            dispatcher["bot_username"] = me.username
        description, short_description = build_bot_descriptions(
            settings.mini_app_url
        )
        await bot.set_my_description(description=description)
        await bot.set_my_short_description(short_description=short_description)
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
