from fastapi import APIRouter

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.statistics.schemas import (
    RecommendationsRequest,
    RecommendationsResponse,
    StatisticsPeriod,
    StatisticsResponse,
)
from backend.modules.statistics.service import (
    generate_recommendations,
    get_statistics,
)

router = APIRouter(
    prefix="/statistics",
    tags=["Statistics"],
)


@router.get("")
async def get_user_statistics(
    user: CurrentUser,
    session: SessionDep,
    period: StatisticsPeriod = "month",
) -> StatisticsResponse:
    """Возвращает персональную статистику пользователя"""

    return await get_statistics(session, user.id, period)


@router.post("/recommendations")
async def get_user_recommendations(
    data: RecommendationsRequest,
    user: CurrentUser,
    session: SessionDep,
) -> RecommendationsResponse:
    """Анализирует статистику с помощью GigaChat"""

    return await generate_recommendations(session, user.id, data.period)
