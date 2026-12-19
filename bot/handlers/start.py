from html import escape

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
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


def build_public_app_link(
    mini_app_url: str,
    invite_code: str | None = None,
) -> str | None:
    """Формирует текстовую ссылку на Mini App (с учётом инвайт-кода)."""
    url = mini_app_url.strip()
    if not url:
        return None
    if invite_code:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}invite={invite_code}"
    return url


@router.message(CommandStart())
async def handle_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    api_client: BackendClient,
    mini_app_url: str,
) -> None:
    """Авторизует пользователя и отправляет кнопку запуска Mini App."""
    if message.from_user is None:
        return

    await state.clear()
    invite_code = extract_invite_code(command.args)
    try:
        auth = await api_client.authenticate_user(to_telegram_user(message.from_user))
    except BackendAPIError as exc:
        await message.answer(
            f"Не удалось подключиться к серверу холодильника: {exc.detail}"
        )
        return

    has_fridge = auth.user.fridge_id is not None
    block_line = (
        f"Вы уже в блоке (комната: <b>{escape(auth.user.room or 'не указана')}</b>)."
        if has_fridge
        else (
            "Сейчас активен персональный режим. "
            "Создать блок или войти по коду соседа можно прямо кнопками ниже."
        )
    )
    invite_line = (
        f"\n🔑 Найдено приглашение в блок: <code>{escape(invite_code)}</code> — "
        "нажмите кнопку <b>«Вступить в блок по приглашению»</b> ниже!"
        if invite_code and not has_fridge
        else ""
    )
    app_link = build_public_app_link(mini_app_url, invite_code=invite_code)
    app_line = (
        f"\n\n🌐 <b>Mini App:</b> {escape(app_link)}" if app_link else ""
    )

    await message.answer(
        f"👋 Привет, <b>{escape(auth.user.name)}</b>! "
        "Кнопки управления закреплены внизу диалога 👇",
        reply_markup=build_main_reply_keyboard(),
    )

    text = (
        f"<b>НЕЙМАРК · Виртуальный холодильник</b>\n\n"
        f"{block_line}{invite_line}\n\n"
        "<b>Что можно делать прямо в этом чате:</b>\n"
        "• Создавать блок кампуса и входить в комнаты соседей по инвайту\n"
        "• Смотреть продукты, сроки, покупки, сделки и долги по кнопкам ниже\n"
        "• Генерировать ИИ-рецепт и быстро списывать продукты в 1 клик\n"
        "• Писать покупки текстом (<i>«купил 1 л молока и 6 яиц»</i>) "
        f"или присылать фото чека{app_line}"
    )
    await message.answer(
        text,
        reply_markup=build_start_inline_keyboard(
            mini_app_url,
            invite_code=invite_code,
            has_fridge=has_fridge,
        ),
    )


@router.message(Command("app"))
async def handle_app(message: Message, mini_app_url: str) -> None:
    """Отправляет ссылку и кнопку открытия Mini App."""
    app_link = build_public_app_link(mini_app_url)
    if app_link is None:
        await message.answer(
            "URL Mini App ещё не настроен. Укажите MINI_APP_URL в .env."
        )
        return
    await message.answer(
        f"🌐 <b>Виртуальный холодильник НЕЙМАРК (Mini App):</b>\n{escape(app_link)}",
        reply_markup=build_mini_app_keyboard(mini_app_url),
    )


@router.message(Command("help"))
async def handle_help(message: Message, mini_app_url: str = "") -> None:
    """Показывает краткую справку по возможностям бота."""
    app_link = build_public_app_link(mini_app_url)
    app_line = f"\n\n🌐 <b>Mini App:</b> {escape(app_link)}" if app_link else ""
    await message.answer(
        "<b>Команды и меню бота:</b>\n"
        "/start — запуск и авторизация\n"
        "/menu — показать кнопки внизу диалога\n"
        "/fridge — мои продукты и быстрое списание\n"
        "/expiry — продукты с истекающим сроком\n"
        "/shopping — интерактивный список покупок\n"
        "/deals — активные сделки и долги\n"
        "/recipe — подобрать ИИ-рецепт\n"
        "/block — мой блок, комната и инвайт-ссылка\n"
        "/join — пошаговый вход в блок по инвайт-коду\n"
        "/app — ссылка на Telegram Mini App\n\n"
        "<b>Быстрый ввод покупок:</b>\n"
        "• Просто отправьте текстовое сообщение со списком покупок.\n"
        "• Или отправьте фото чека (подпись <code>фото</code> — "
        f"если это фото продуктов, а не чек).{app_line}",
        reply_markup=build_main_reply_keyboard(),
    )
