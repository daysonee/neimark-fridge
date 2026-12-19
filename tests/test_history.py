from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.database import get_session
from backend.core.dependencies import get_current_user
from backend.models import User
from backend.modules.history.router import router


def test_history_dates() -> None:
    """Проверяет границы московского дня и отклонение обратного диапазона"""
    app = FastAPI()
    app.include_router(router)
    session = AsyncMock(spec=AsyncSession)
    session.scalars.return_value = Mock()
    session.scalars.return_value.all.return_value = []
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: User(id=1)

    with TestClient(app) as client:
        response = client.get("/history?date_from=2026-12-19&date_to=2026-12-19")
        assert response.status_code == 200
        statement = session.scalars.await_args.args[0]
        params = statement.compile().params.values()
        assert datetime(2026, 12, 18, 21, tzinfo=UTC) in params
        assert datetime(2026, 12, 19, 21, tzinfo=UTC) in params

        response = client.get("/history?date_from=2026-12-20&date_to=2026-12-19")
        assert response.status_code == 422
        session.scalars.assert_awaited_once()
