import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture(autouse=True)
def fresh_settings(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://unused")
    monkeypatch.setenv("SESSION_SECRET", "s" * 48)
    monkeypatch.setenv("PASSWORD_PEPPER", "p" * 48)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_health():
    response = TestClient(create_app()).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(("environment", "status"), [("development", 200), ("production", 404)])
def test_documentation_is_not_published_in_production(monkeypatch, environment, status):
    monkeypatch.setenv("ENVIRONMENT", environment)
    assert TestClient(create_app()).get("/api/openapi.json").status_code == status
