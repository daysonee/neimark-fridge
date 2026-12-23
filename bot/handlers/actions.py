from uuid import uuid4

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.api_client import BackendAPIError, BackendClient
from bot.formatting import format_qty, format_unit
from bot.handlers.start import to_telegram_user

router = Router(name="actions")


@router.callback_query(F.data.startswith("deal:"))
async def handle_deal_action(
    callback: CallbackQuery,
    api_client: BackendClient,
) -> None:
    """Быстрое принятие или отклонение сделки из уведомления."""
    if not callback.data:
        return

    parts = callback.data.split(":")
    if len(parts) != 3 or parts[1] not in {"accept", "reject", "confirm"}:
        await callback.answer("Некорректное действие", show_alert=True)
        return

    action = parts[1]
    try:
        deal_id = int(parts[2])
    except ValueError:
        await callback.answer("Некорректный ID сделки", show_alert=True)
        return

    try:
        auth = await api_client.authenticate_user(to_telegram_user(callback.from_user))
        if action == "accept":
            await api_client.accept_deal(auth.access_token, deal_id)
            status_text = f"Сделка №{deal_id} принята. Запасы зарезервированы."
        elif action == "confirm":
            await api_client.confirm_deal(auth.access_token, deal_id)
            status_text = f"Передача по сделке №{deal_id} подтверждена."
        else:
            await api_client.reject_deal(auth.access_token, deal_id)
            status_text = f"Сделка №{deal_id} отклонена."
    except BackendAPIError as exc:
        await callback.answer(exc.detail, show_alert=True)
        return

    if isinstance(callback.message, Message):
        original = callback.message.text or ""
        await callback.message.edit_text(f"{original}\n\n<b>{status_text}</b>")
    await callback.answer(status_text)


@router.callback_query(F.data.startswith("debt_return:"))
async def handle_debt_return_action(
    callback: CallbackQuery,
    api_client: BackendClient,
) -> None:
    """Быстрое подтверждение или отклонение заявки на возврат долга."""
    if not callback.data:
        return

    parts = callback.data.split(":")
    if len(parts) == 3:
        await callback.answer(
            "Кнопка устарела. Обновите список долгов.", show_alert=True
        )
        return
    if len(parts) != 4 or parts[1] not in {"confirm", "reject"}:
        await callback.answer("Некорректное действие", show_alert=True)
        return

    action = parts[1]
    try:
        debt_id, request_id = int(parts[2]), int(parts[3])
    except ValueError:
        await callback.answer("Некорректный ID долга", show_alert=True)
        return

    try:
        auth = await api_client.authenticate_user(to_telegram_user(callback.from_user))
        debt = await api_client.get_debt(auth.access_token, debt_id)
        if not any(r.id == request_id and r.status == "pending" for r in debt.returns):
            await callback.answer(
                "Заявка устарела. Обновите список долгов.",
                show_alert=True,
            )
            return

        if action == "confirm":
            updated = await api_client.confirm_debt_return(
                auth.access_token, debt_id, request_id
            )
            rem = format_qty(updated.remaining_quantity)
            unit = format_unit(updated.unit)
            status_text = (
                f"Возврат по долгу №{debt_id} подтверждён. Остаток: {rem} {unit}."
            )
        else:
            await api_client.reject_debt_return(auth.access_token, debt_id, request_id)
            status_text = f"Заявка на возврат по долгу №{debt_id} отклонена."
    except BackendAPIError as exc:
        await callback.answer(exc.detail, show_alert=True)
        return

    if isinstance(callback.message, Message):
        original = callback.message.text or ""
        await callback.message.edit_text(f"{original}\n\n<b>{status_text}</b>")
    await callback.answer(status_text)


@router.callback_query(F.data.startswith("debt_req:send:"))
async def handle_debt_return_send(
    callback: CallbackQuery,
    api_client: BackendClient,
) -> None:
    """Отправляет кредитору заявку о полном возврате долга из меню бота."""
    if not callback.data:
        return
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Некорректное действие", show_alert=True)
        return
    try:
        debt_id = int(parts[2])
    except ValueError:
        await callback.answer("Некорректный ID долга", show_alert=True)
        return

    try:
        auth = await api_client.authenticate_user(to_telegram_user(callback.from_user))
        debt = await api_client.get_debt(auth.access_token, debt_id)
        await api_client.request_debt_return(
            auth.access_token,
            debt_id,
            debt.remaining_quantity,
            uuid4(),
        )
    except BackendAPIError as exc:
        await callback.answer(exc.detail, show_alert=True)
        return

    note = f"Заявка на возврат «{debt.product_name}» отправлена соседу."
    if isinstance(callback.message, Message):
        original = callback.message.text or ""
        await callback.message.edit_text(f"{original}\n\n<b>{note}</b>")
    await callback.answer("Заявка отправлена!")
