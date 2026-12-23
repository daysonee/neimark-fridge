from io import BytesIO
from typing import Any
from uuid import uuid4

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from pydantic import ValidationError

from backend.modules.ai.schemas import ImageProductDraft, ProductDraft
from backend.modules.products.schemas import ProductCreate
from bot.api_client import BackendAPIError, BackendClient
from bot.formatting import format_qty, format_unit
from bot.handlers.start import to_telegram_user
from bot.keyboards import build_draft_confirm_keyboard, build_post_add_keyboard

router = Router(name="recognition")


class DraftConfirmState(StatesGroup):
    """Состояние подтверждения распознанных черновиков."""

    waiting_confirmation = State()


def drafts_to_products(
    drafts: list[ProductDraft] | list[ImageProductDraft],
) -> tuple[list[ProductCreate], list[str]]:
    """Преобразует распознанные черновики в валидные карточки ProductCreate."""
    ready: list[ProductCreate] = []
    skipped: list[str] = []

    for draft in drafts:
        if draft.quantity is None or draft.unit is None:
            skipped.append(
                f"«{draft.name}» — не удалось точно определить количество/единицу"
            )
            continue

        expires_on = getattr(draft, "expires_on", None)
        try:
            if expires_on is not None:
                product = ProductCreate(
                    name=draft.name,
                    quantity=draft.quantity,
                    unit=draft.unit,
                    category=draft.category,
                    expires_on=expires_on,
                    expiry_source="recognized",
                )
            else:
                product = ProductCreate(
                    name=draft.name,
                    quantity=draft.quantity,
                    unit=draft.unit,
                    category=draft.category,
                )
            ready.append(product)
        except ValidationError as exc:
            error = exc.errors()[0]
            detail = error.get("ctx", {}).get("error") or error["msg"]
            skipped.append(f"«{draft.name}» — {detail}")

    return ready, skipped


def format_draft_preview(
    ready: list[ProductCreate],
    skipped: list[str],
    warnings: list[str],
) -> str:
    """Форматирует сообщение с предпросмотром распознанных продуктов."""
    lines: list[str] = ["<b>Распознанные продукты:</b>"]

    if ready:
        for index, item in enumerate(ready, start=1):
            qty = format_qty(item.quantity)
            unit_label = format_unit(item.unit)
            parts = [f"{index}. <b>{item.name}</b> — {qty} {unit_label}"]
            if item.category:
                parts.append(f"({item.category})")
            if item.expires_on:
                parts.append(f"до {item.expires_on.strftime('%d.%m.%Y')}")
            lines.append(" ".join(parts))
    else:
        lines.append("Нет позиций с полным количеством и единицей измерения.")

    if skipped:
        lines.append("\n<b>Требуют уточнения в Mini App:</b>")
        for note in skipped:
            lines.append(f"• {note}")

    if warnings:
        lines.append("\n<b>Замечания ИИ:</b>")
        for warn in warnings:
            lines.append(f"• {warn}")

    if ready:
        lines.append("\nПодтвердить добавление в холодильник?")
    return "\n".join(lines)


async def _show_draft(
    status_msg: Message,
    state: FSMContext,
    drafts: list[ProductDraft] | list[ImageProductDraft],
    warnings: list[str],
) -> None:
    ready, skipped = drafts_to_products(drafts)
    draft_id = uuid4().hex
    await state.set_state(DraftConfirmState.waiting_confirmation)
    await state.update_data(
        draft_id=draft_id,
        draft_items=[
            item.model_dump(mode="json", exclude_unset=True) for item in ready
        ],
    )

    preview = format_draft_preview(ready, skipped, warnings)
    await status_msg.edit_text(
        preview,
        reply_markup=build_draft_confirm_keyboard(bool(ready), draft_id),
    )


@router.message(F.text & ~F.text.startswith("/"))
async def handle_text_recognition(
    message: Message,
    state: FSMContext,
    api_client: BackendClient,
) -> None:
    """Распознаёт покупки из текстового сообщения через GigaChat."""
    if message.from_user is None or not message.text:
        return

    status_msg = await message.answer("Распознаю продукты с помощью ИИ...")
    try:
        auth = await api_client.authenticate_user(to_telegram_user(message.from_user))
        result = await api_client.recognize_text(auth.access_token, message.text)
    except BackendAPIError as exc:
        await status_msg.edit_text(f"Не удалось распознать текст: {exc.detail}")
        return

    await _show_draft(status_msg, state, result.items, result.warnings)


@router.message(F.photo)
async def handle_photo_recognition(
    message: Message,
    bot: Bot,
    state: FSMContext,
    api_client: BackendClient,
) -> None:
    """Распознаёт продукты с фото чека или упаковки через GigaChat."""
    if message.from_user is None or not message.photo:
        return

    caption = (message.caption or "").strip().lower()
    is_product_photo = "фото" in caption or "продукт" in caption or "упаков" in caption
    mode_label = "фотографию продуктов" if is_product_photo else "кассовый чек"

    status_msg = await message.answer(f"Анализирую {mode_label} с помощью ИИ...")
    largest_photo = message.photo[-1]
    buffer = BytesIO()
    await bot.download(largest_photo, destination=buffer)
    image_bytes = buffer.getvalue()

    try:
        auth = await api_client.authenticate_user(to_telegram_user(message.from_user))
        if is_product_photo:
            result = await api_client.recognize_photo(auth.access_token, image_bytes)
        else:
            result = await api_client.recognize_receipt(auth.access_token, image_bytes)
    except BackendAPIError as exc:
        await status_msg.edit_text(f"Не удалось распознать изображение: {exc.detail}")
        return

    await _show_draft(status_msg, state, result.items, result.warnings)


@router.callback_query(F.data.startswith("draft:confirm"))
async def handle_draft_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    api_client: BackendClient,
) -> None:
    """Сохраняет подтверждённые черновики продуктов в холодильник."""
    data: dict[str, Any] = await state.get_data()
    draft_id = data.get("draft_id")
    if not draft_id or callback.data != f"draft:confirm:{draft_id}":
        await callback.answer("Черновик устарел. Откройте последний.", show_alert=True)
        return
    raw_items: list[dict[str, Any]] = data.get("draft_items", [])
    if not raw_items:
        await callback.answer("Черновик устарел или пуст", show_alert=True)
        await state.clear()
        return

    try:
        items = [ProductCreate.model_validate(item) for item in raw_items]
    except ValidationError:
        await callback.answer(
            "Черновик устарел. Проверьте сроки годности и добавьте продукты заново",
            show_alert=True,
        )
        await state.clear()
        return

    try:
        auth = await api_client.authenticate_user(to_telegram_user(callback.from_user))
        created = await api_client.create_products_batch(auth.access_token, items)
    except BackendAPIError as exc:
        await callback.answer(f"Ошибка сохранения: {exc.detail}", show_alert=True)
        return

    await state.clear()
    names = ", ".join(item.name for item in created)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            f"✅ Добавлено в холодильник ({len(created)} шт.): <b>{names}</b>",
            reply_markup=build_post_add_keyboard(),
        )
    await callback.answer("Продукты добавлены!")


@router.callback_query(F.data.startswith("draft:cancel"))
async def handle_draft_cancel(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    """Отменяет добавление распознанных черновиков."""
    draft_id = await state.get_value("draft_id")
    if not draft_id or callback.data != f"draft:cancel:{draft_id}":
        await callback.answer("Черновик устарел. Откройте последний.", show_alert=True)
        return
    await state.clear()
    if isinstance(callback.message, Message):
        await callback.message.edit_text("Добавление продуктов отменено.")
    await callback.answer("Отменено")
