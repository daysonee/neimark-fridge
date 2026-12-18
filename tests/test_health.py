from fastapi.testclient import TestClient

from backend.main import app


def test_health_check() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_method_not_allowed() -> None:
    with TestClient(app) as client:
        response = client.post("/health")

    assert response.status_code == 405
