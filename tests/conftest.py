import os
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/chatbot_test")
os.environ.setdefault(
    "APP_DATA_DATABASE_URL",
    "postgresql+asyncpg://test:test@127.0.0.1:5432/chatbot_test",
)
os.environ.setdefault("LLM_BASE_URL", "https://api.groq.com/openai/v1")
os.environ.setdefault("LLM_API_KEY", "unit-test-key")
os.environ.setdefault("LLM_MODEL", "unit-test-tool-model")
os.environ.setdefault("JWT_ALGORITHM", "HS256")
TEST_JWT_SECRET = "unit-test-jwt-secret-0123456789-abcdef"
os.environ.setdefault("JWT_SECRET", TEST_JWT_SECRET)
os.environ.setdefault("CORS_ORIGINS", "[]")

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    os.environ["APP_DATA_DATABASE_URL"] = TEST_DATABASE_URL

from app.api.deps import get_db  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.services.chat_service import ChatService  # noqa: E402
from app.services.llm.base import LLMResult  # noqa: E402
from app.services.runtime import get_chat_service  # noqa: E402


def build_test_settings(**overrides) -> Settings:
    values = {
        "app_env": "test",
        "app_name": "SPLITBOT_TEST",
        "bot_role": "test expense assistant",
        "database_url": TEST_DATABASE_URL
        or "postgresql+asyncpg://test:test@127.0.0.1:5432/chatbot_test",
        "app_data_database_url": TEST_DATABASE_URL
        or "postgresql+asyncpg://test:test@127.0.0.1:5432/chatbot_test",
        "llm_base_url": "https://api.groq.com/openai/v1",
        "llm_api_key": "unit-test-key",
        "llm_model": "unit-test-tool-model",
        "jwt_algorithm": "HS256",
        "jwt_secret": TEST_JWT_SECRET,
        "cors_origins": [],
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class FakeLLMProvider:
    def __init__(self):
        self.calls = 0
        self.error: Exception | None = None
        self.started = None
        self.release = None

    async def generate(self, context, chat_id, user_id):
        self.calls += 1
        if self.started:
            self.started.set()
        if self.release:
            await self.release.wait()
        if self.error:
            raise self.error
        return LLMResult(
            content="Fake answer",
            model="unit-test-tool-model",
            input_tokens=3,
            output_tokens=2,
            tools_used=[],
        )

    async def close(self):
        return None


@pytest_asyncio.fixture
async def test_database():
    if not TEST_DATABASE_URL:
        pytest.skip("Set TEST_DATABASE_URL to an isolated PostgreSQL database ending in _test")

    database_name = make_url(TEST_DATABASE_URL).database
    if not database_name or not database_name.lower().endswith("_test"):
        raise RuntimeError(
            "Refusing to reset TEST_DATABASE_URL unless its database name ends in _test"
        )

    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
def test_settings():
    return build_test_settings()


@pytest_asyncio.fixture
async def api(test_database, test_settings):
    settings = test_settings
    provider = FakeLLMProvider()
    service = ChatService(provider, settings)

    async def override_get_db():
        async with test_database() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_chat_service] = lambda: service

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield SimpleNamespace(
            client=client,
            provider=provider,
            service=service,
            settings=settings,
            sessions=test_database,
        )

    app.dependency_overrides.clear()
