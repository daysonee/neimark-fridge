import re
from html import unescape
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import make_transient_to_detached

from backend.core.database import get_session
from backend.core.dependencies import get_current_user
from backend.main import app
from backend.models import User
from backend.modules.fridges import membership, service
from backend.modules.fridges.schemas import LeavePreview
from backend.modules.statistics import service as stats
from backend.modules.users import service as users


def profile_client(mp: pytest.MonkeyPatch, session: AsyncSession) -> TestClient:
    user = User(id=1, name="Аня", fridge_id=3, room="1", telegram_id=23, username=None)
    make_transient_to_detached(user)
    session.add(user)
    mp.setitem(app.dependency_overrides, get_current_user, lambda: user)
    mp.setitem(app.dependency_overrides, get_session, lambda: session)
    mp.setattr(session, "get", AsyncMock(return_value=None))
    mp.setattr(service, "get_fridge_members", AsyncMock(return_value=[]))
    mp.setattr(
        stats,
        "get_statistics",
        AsyncMock(
            return_value={
                "total_operations": 0,
                "operations": {"transfer_in": 0, "transfer_out": 0},
            }
        ),
    )
    mp.setattr(users, "get_settings", AsyncMock(return_value={}))
    return TestClient(app)


def test_leave_uses_displayed_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    old = LeavePreview(fridge_id=3, deals=[], debts=[])
    new = LeavePreview(fridge_id=4, deals=[], debts=[])
    preview = AsyncMock(side_effect=[old, new])
    leave = AsyncMock(side_effect=HTTPException(409, "Список изменился"))
    monkeypatch.setattr(membership, "get_leave_preview", preview)
    monkeypatch.setattr(membership, "leave_fridge", leave)
    with profile_client(monkeypatch, AsyncSession()) as client:
        page = client.get("/app/partials/profile/leave-preview")
        match = re.search('name="preview_json" value="([^"]+)"', page.text)
        assert match
        url = "/app/partials/profile/leave-confirm"
        assert client.post(url).status_code == 422
        result = client.post(url, data={"preview_json": unescape(match[1])})
    assert leave.await_args and leave.await_args.args[2].preview == old
    assert "Список изменился" in result.text
    assert "preview_json" in result.text


@pytest.mark.parametrize("failure", [False, True])
def test_profile_after_ai_rollback(
    monkeypatch: pytest.MonkeyPatch, failure: bool
) -> None:
    from backend.modules.statistics.schemas import RecommendationsResponse

    session = AsyncSession()

    async def recommend(*args: object) -> RecommendationsResponse:
        await session.rollback()
        if failure:
            raise HTTPException(502, "Ошибка анализа")
        return RecommendationsResponse(
            summary="Результат анализа", recommendations=["Совет"]
        )

    monkeypatch.setattr(stats, "generate_recommendations", recommend)
    with profile_client(monkeypatch, session) as client:
        response = client.post("/app/partials/profile/recommendations")
    assert ("Ошибка анализа" if failure else "Результат анализа") in response.text
