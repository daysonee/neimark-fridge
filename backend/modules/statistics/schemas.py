from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.modules.products.schemas import Unit

StatisticsPeriod = Literal["week", "month", "all"]

RecommendationText = Annotated[
    str,
    Field(min_length=1, max_length=500),
]


class OperationCounts(BaseModel):
    """Количество операций с продуктами"""

    added: int = 0
    consumed: int = 0
    discarded: int = 0
    transfer_in: int = 0
    transfer_out: int = 0
    updated: int = 0
    correction: int = 0


class ProductStatistics(BaseModel):
    """Статистика конкретного продукта"""

    name: str
    unit: Unit
    additions: int = 0
    added: Decimal = Decimal("0")
    consumed: Decimal = Decimal("0")
    discarded: Decimal = Decimal("0")
    transferred: Decimal = Decimal("0")
    received: Decimal = Decimal("0")


class DailyActivity(BaseModel):
    """Количество операций за день"""

    day: date
    operations: int


class StatisticsResponse(BaseModel):
    """Персональная статистика пользователя"""

    period: StatisticsPeriod
    total_operations: int
    operations: OperationCounts
    products: list[ProductStatistics]
    daily_activity: list[DailyActivity]


class RecommendationsRequest(BaseModel):
    """Параметры анализа статистики"""

    model_config = ConfigDict(extra="forbid")
    period: StatisticsPeriod = "month"


class RecommendationsResponse(BaseModel):
    """Персональные рекомендации нейросети"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    summary: str = Field(min_length=1, max_length=1000)
    recommendations: list[RecommendationText] = Field(
        min_length=1,
        max_length=5,
    )
