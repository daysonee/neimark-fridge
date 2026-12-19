from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.history.schemas import HistoryRead
from backend.modules.history.service import get_history

router = APIRouter(prefix="/history", tags=["History"])


@router.get("")
async def list_history(
    session: SessionDep,
    user: CurrentUser,
    event_type: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[HistoryRead]:
    """Возвращает личную историю операций"""
    events = await get_history(
        session,
        user.id,
        event_type=event_type,
        search=search,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return [HistoryRead.model_validate(event) for event in events]
