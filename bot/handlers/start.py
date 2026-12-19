from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message
from aiogram.types import User as TgUser

from backend.modules.auth.schemas import TelegramUser
from bot.api_client import BackendAPIError, BackendClient
from bot.keyboards import (
    build_main_reply_keyboard,
    build_mini_app_keyboard,
    build_start_inline_keyboard,
)

router = Router(name="start")


def to_telegram_user(tg_user: TgUser) -> TelegramUser:
    """Преобразует пользователя Aiogram в схему авторизации бэкенда."""
    name = tg_user.first_name or tg_user.username or f"User {tg_user.id}"
    return TelegramUser(
        id=tg_user.id,
        first_name=name[:128],
        username=tg_user.username[:64] if tg_user.username else None,
    )


def extract_invite_code(args: str | None) -> str | None:
    """Извлекает код приглашения из параметра /start invite_CODE."""
    if not args:
        return None
    cleaned = args.strip()
    if cleaned.startswith("invite_"):
        code = cleaned.removeprefix("invite_").strip()
        return code or None
    return None


@router.message(CommandStart())
async def handle_start(
    message: Message,
    command: CommandObject,
    api_client: BackendClient,
    mini_app_url: str,
) -> None:
    """Авторизует пользователя и отправляет кнопку запуска Mini App."""
    if message.from_user is None:
        return

    invite_code = extract_invite_code(command.args)
    try:
        auth = await api_client.authenticate_user(to_telegram_user(message.from_user))
    except BackendAPIError as exc:
        await message.answer(
            f"Не удалось подключиться к серверу холодильника: {exc.detail}"
        )
        return

    block_line = (
        f"Вы уже в блоке (комната: {auth.user.room or 'не указана'})."
        if auth.user.fridge_id is not None
        else (
            "Сейчас активен персональный режим. "
            "В Mini App можно создать блок или войти по коду."
        )
    )
    invite_line = (
        f"\nКод приглашения из ссылки: <code>{invite_code}</code>\n"
        f"Вступить прямо в чате: <code>/join {invite_code} 412</code>"
        if invite_code
        else ""
    )

    await message.answer(
        f"👋 Привет, <b>{auth.user.name}</b>! "
        "Кнопки управления закреплены внизу диалога 👇",
        reply_markup=build_main_reply_keyboard(),
    )

    text = (
        f"<b>НЕЙМАРК · Виртуальный холодильник</b>\n\n"
        f"{block_line}{invite_line}\n\n"
        "<b>Что можно делать прямо в этом чате:</b>\n"
        "• Смотреть продукты, сроки, покупки, сделки и долги по кнопкам ниже\n"
        "• Генерировать ИИ-рецепт и быстро списывать продукты в 1 клик\n"
        "• Писать покупки текстом (<i>«купил 1 л молока и 6 яиц»</i>) "
        "или присылать фото чека"
    )
    await message.answer(
        text,
        reply_markup=build_start_inline_keyboard(
            mini_app_url, invite_code=invite_code
        ),
    )


@router.message(Command("app"))
async def handle_app(message: Message, mini_app_url: str) -> None:
    """Отправляет кнопку открытия Mini App."""
    keyboard = build_mini_app_keyboard(mini_app_url)
    if keyboard is None:
        await message.answer(
            "URL Mini App ещё не настроен. Укажите MINI_APP_URL в .env."
        )
        return
    await message.answer(
        "Откройте <b>Виртуальный холодильник НЕЙМАРК</b>:",
        reply_markup=keyboard,
    )


@router.message(Command("help"))
async def handle_help(message: Message) -> None:
    """Показывает краткую справку по возможностям бота."""
    await message.answer(
        "<b>Команды и меню бота:</b>\n"
        "/start — запуск и авторизация\n"
        "/menu — показать кнопки внизу диалога\n"
        "/fridge — мои продукты и быстрое списание\n"
        "/expiry — продукты с истекающим сроком\n"
        "/shopping — интерактивный список покупок\n"
        "/deals — активные сделки и долги\n"
        "/recipe — подобрать ИИ-рецепт\n"
        "/block — мой блок и инвайт-код\n"
        "/join <code>КОД КОМНАТА</code> — вступить в блок соседа\n"
        "/app — ссылка на Telegram Mini App\n\n"
        "<b>Быстрый ввод покупок:</b>\n"
        "• Просто отправьте текстовое сообщение со списком покупок.\n"
        "• Или отправьте фото чека (подпись <code>фото</code> — "
        "если это фото продуктов, а не чек).",
        reply_markup=build_main_reply_keyboard(),
    )
