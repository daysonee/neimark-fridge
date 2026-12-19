from aiogram import Router

from bot.handlers.actions import router as actions_router
from bot.handlers.menu import router as menu_router
from bot.handlers.recognition import router as recognition_router
from bot.handlers.start import router as start_router


def build_root_router() -> Router:
    """Объединяет все роутеры Telegram-бота."""
    root = Router(name="root")
    root.include_router(start_router)
    root.include_router(menu_router)
    root.include_router(actions_router)
    root.include_router(recognition_router)
    return root
