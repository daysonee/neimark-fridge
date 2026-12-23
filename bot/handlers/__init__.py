from aiogram import F, Router
from aiogram.enums import ChatType

from bot.handlers.actions import router as actions_router
from bot.handlers.menu import router as menu_router
from bot.handlers.recognition import router as recognition_router
from bot.handlers.start import router as start_router


def build_root_router() -> Router:
    """Объединяет все роутеры Telegram-бота."""
    root = Router(name="root")
    root.message.filter(F.chat.type == ChatType.PRIVATE)
    root.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)
    root.include_router(start_router)
    root.include_router(menu_router)
    root.include_router(actions_router)
    root.include_router(recognition_router)
    return root
