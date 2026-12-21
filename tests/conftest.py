import os
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from httpx import ASGITransport, AsyncClient
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import HealthcheckWaitStrategy

from app.core.config import get_settings
from tests.fake_claude import FakeClaude

MONGO_IMAGE = "mongodb/mongodb-atlas-local:8"
ORIGIN = "http://localhost:5173"


@pytest.fixture(scope="session")
def mongodb_uri() -> Iterator[str]:
    """A real MongoDB. TEST_MONGODB_URI reuses one that is already running."""
    if uri := os.environ.get("TEST_MONGODB_URI"):
        yield uri
        return
    container = (
        DockerContainer(MONGO_IMAGE)
        .with_exposed_ports(27017)
        .waiting_for(HealthcheckWaitStrategy().with_startup_timeout(120))
    )
    with container:
        host, port = container.get_container_host_ip(), container.get_exposed_port(27017)
        yield f"mongodb://{host}:{port}/?directConnection=true"


@pytest.fixture(scope="session")
def test_env(mongodb_uri: str) -> Iterator[None]:
    values = {
        "ENVIRONMENT": "test",
        "MONGODB_URI": mongodb_uri,
        "MONGODB_DB": f"test_{uuid.uuid4().hex[:8]}",
        "SESSION_SECRET": "test-session-secret-" + "s" * 32,
        "PASSWORD_PEPPER": "test-password-pepper-" + "p" * 32,
        "ANTHROPIC_API_KEY": "",  # no test may call the real API, which costs money
        "ALLOWED_ORIGINS": f'["{ORIGIN}"]',
    }
    with pytest.MonkeyPatch.context() as patch:
        for key, value in values.items():
            patch.setenv(key, value)
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


@pytest.fixture(scope="session")
async def database_name(test_env: None) -> AsyncIterator[str]:
    from app.core.db import init_db

    settings = get_settings()
    client = await init_db(settings)
    yield settings.mongodb_db
    await client.drop_database(settings.mongodb_db)
    await client.close()


@pytest.fixture
async def database(database_name: str) -> AsyncIterator[None]:
    """An empty database for each test that asks for it."""
    yield
    from app.core.db import DOCUMENT_MODELS

    for model in DOCUMENT_MODELS:
        await model.get_pymongo_collection().delete_many({})


@pytest.fixture
async def client(database: None) -> AsyncIterator[AsyncClient]:
    from app.main import create_app

    # https, so the client sends back the Secure cookie.
    transport = ASGITransport(app=create_app())
    async with AsyncClient(
        transport=transport, base_url="https://test", headers={"Origin": ORIGIN}
    ) as http:
        yield http


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    """Claude is available and answers what the test says."""
    from app.modules.ai import service

    fake = FakeClaude()
    monkeypatch.setattr(service, "_client", fake.client)
    return fake
