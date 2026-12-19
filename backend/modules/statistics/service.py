import json
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import HistoryEvent
from backend.modules.ai.client import generate_text
from backend.modules.ai.prompts import STATISTICS_PROMPT
from backend.modules.ai.service import extract_json
from backend.modules.statistics.schemas import (
    DailyActivity,
    OperationCounts,
    ProductStatistics,
    RecommendationsResponse,
    StatisticsPeriod,
    StatisticsResponse,
)

MOSCOW = ZoneInfo("Europe/Moscow")


def get_period_start(period: StatisticsPeriod) -> datetime | None:
    """Определяет начало выбранного периода"""

    if period == "all":
        return None
    today = datetime.now(MOSCOW).date()
    days = 7 if period == "week" else 30
    start_date = today - timedelta(days=days - 1)
    return datetime.combine(
        start_date,
        time.min,
        tzinfo=MOSCOW,
    )


async def get_statistics(
    session: AsyncSession,
    user_id: int,
    period: StatisticsPeriod,
) -> StatisticsResponse:
    """Рассчитывает статистику по истории пользователя"""

    start = get_period_start(period)
    conditions = [HistoryEvent.user_id == user_id]
    if start is not None:
        conditions.append(HistoryEvent.created_at >= start)

    statement = (
        select(
            HistoryEvent.product_name,
            HistoryEvent.unit,
            HistoryEvent.event_type,
            func.count(HistoryEvent.id),
            func.sum(HistoryEvent.quantity_delta),
        )
        .where(*conditions)
        .group_by(
            HistoryEvent.product_name,
            HistoryEvent.unit,
            HistoryEvent.event_type,
        )
        .order_by(
            HistoryEvent.product_name,
            HistoryEvent.unit,
        )
    )

    result = await session.execute(statement)
    operations = OperationCounts()
    products: dict[tuple[str, str], ProductStatistics] = {}
    total_operations = 0
    for name, unit, event_type, count, quantity in result.all():
        total_operations += count
        key = (name, unit)
        if key not in products:
            products[key] = ProductStatistics.model_validate(
                {"name": name, "unit": unit}
            )

        product = products[key]
        amount = Decimal(quantity)
        match event_type:
            case "added":
                operations.added += count
                product.additions += count
                product.added += amount
            case "consumed":
                operations.consumed += count
                product.consumed += abs(amount)
            case "discarded":
                operations.discarded += count
                product.discarded += abs(amount)
            case "transfer_in":
                operations.transfer_in += count
                product.received += amount
            case "transfer_out":
                operations.transfer_out += count
                product.transferred += abs(amount)
            case "updated":
                operations.updated += count
            case "correction":
                operations.correction += count
    day = cast(
        func.timezone(
            "Europe/Moscow",
            HistoryEvent.created_at,
        ),
        Date,
    )

    daily_statement = (
        select(
            day,
            func.count(HistoryEvent.id),
        )
        .where(*conditions)
        .group_by(day)
        .order_by(day)
    )

    daily_result = await session.execute(daily_statement)
    daily_activity = [
        DailyActivity(
            day=activity_date,
            operations=count,
        )
        for activity_date, count in daily_result.all()
    ]
    sorted_products = sorted(
        products.values(),
        key=lambda item: (-item.additions, item.name),
    )
    return StatisticsResponse(
        period=period,
        total_operations=total_operations,
        operations=operations,
        products=sorted_products,
        daily_activity=daily_activity,
    )


async def generate_recommendations(
    session: AsyncSession,
    user_id: int,
    period: StatisticsPeriod,
) -> RecommendationsResponse:
    """Формирует рекомендации на основе статистики пользователя"""

    statistics = await get_statistics(
        session,
        user_id,
        period,
    )

    if statistics.total_operations == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Недостаточно данных для анализа",
        )

    selected_products = sorted(
        statistics.products,
        key=lambda item: (
            item.discarded > 0,
            item.additions,
        ),
        reverse=True,
    )[:30]

    payload = {
        "period": statistics.period,
        "total_operations": statistics.total_operations,
        "operations": statistics.operations.model_dump(),
        "total_product_groups": len(statistics.products),
        "products": [item.model_dump(mode="json") for item in selected_products],
    }

    user_text = json.dumps(
        payload,
        ensure_ascii=False,
    )

    await session.rollback()
    content = await generate_text(system_prompt=STATISTICS_PROMPT, user_text=user_text)
    try:
        return RecommendationsResponse.model_validate_json(extract_json(content))
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Не удалось распознать рекомендации ИИ",
        ) from error
