from fastapi.testclient import TestClient
from pydantic import SecretStr
from pytest import MonkeyPatch

from backend.core.config import settings
from backend.main import app
from backend.modules.auth.service import (
    create_access_token,
    decode_access_token,
)


def test_unauthorized_profile() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/me")
    assert response.status_code == 401


def test_invalid_telegram_data(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "bot_token", SecretStr("test-token"))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/telegram", json={"init_data": "auth_date=123&hash=invalid"}
        )
    assert response.status_code == 401


def test_jwt_roundtrip(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "jwt_secret", SecretStr("a" * 64))
    token = create_access_token(123)
    assert decode_access_token(token) == 123
