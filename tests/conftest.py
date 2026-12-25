"""Shared live-service fixtures. Tests must use dedicated TEST_DATABASE_URL/TEST_REDIS_URL."""

from collections.abc import AsyncGenerator
import os
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Select the dedicated test services before importing the application/session modules.
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")
if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
else:
    # Safe placeholder lets unit-only pytest collection import the app; live fixtures skip.
    os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test_user:test_password@127.0.0.1:5432/ozones_test")
if TEST_REDIS_URL:
    os.environ["REDIS_URL"] = TEST_REDIS_URL
else:
    os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/15")
os.environ.setdefault("ENVIRONMENT", "testing")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-not-for-production-000000000000")
os.environ.setdefault("JWT_SECRET_KEY", "test-only-jwt-secret-key-not-for-production-000000000000")
os.environ.setdefault("EMAIL_BACKEND", "mock")
os.environ.setdefault("PAYMENT_DEFAULT_PROVIDER", "mock")
os.environ.setdefault("DB_POOL_SIZE", "2")
os.environ.setdefault("DB_MAX_OVERFLOW", "2")

from app.database.session import AsyncSessionLocal, get_db_session  # noqa: E402
from app.main import app  # noqa: E402


def _require_live_services() -> None:
    if not TEST_DATABASE_URL:
        pytest.skip("Set TEST_DATABASE_URL to a dedicated disposable PostgreSQL test database.")
    if not TEST_REDIS_URL:
        pytest.skip("Set TEST_REDIS_URL to a dedicated Redis test database (for example DB 1).")


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    _require_live_services()
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            if session.in_transaction():
                await session.rollback()


@pytest_asyncio.fixture
async def migrator_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Elevated migration-role session used only to seed protected trigger test rows."""
    _require_live_services()
    sync_url = os.getenv("DATABASE_URL_SYNC")
    if not sync_url:
        pytest.skip("Set DATABASE_URL_SYNC to the dedicated ozones_migrator URL for this fixture.")
    # SQLAlchemy's Psycopg 3 dialect supports both sync and async engines.
    # Reuse the same driver for async fixture sessions to avoid an extra native dependency.
    async_url = sync_url.replace("postgresql://", "postgresql+psycopg://", 1)
    async_url = async_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    engine = create_async_engine(async_url, pool_size=1, max_overflow=0, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with factory() as session:
            yield session
            if session.in_transaction():
                await session.rollback()
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    _require_live_services()

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        async with AsyncSessionLocal() as session:
            try:
                yield session
            finally:
                if session.in_transaction():
                    await session.rollback()

    app.dependency_overrides[get_db_session] = _override_db
    try:
        async with app.router.lifespan_context(app):
            runtime_status = getattr(app.state, "runtime_status", {})
            if not runtime_status.get("redis_connected") or not runtime_status.get("arq_connected"):
                pytest.fail(
                    "Live test lifespan requires both Redis and ARQ connections; "
                    f"reported status: {runtime_status!r}"
                )
            # Every test uses a dedicated TEST_REDIS_URL. Clearing only that DB
            # prevents rate-limit buckets from leaking across test cases.
            await app.state.redis_client.flushdb()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
                yield ac
    finally:
        app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def tenant_a_headers(client: AsyncClient) -> dict[str, str]:
    suffix = uuid4().hex[:12]
    email = f"owner_a_{suffix}@ozones.test"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Owner A"},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    org_response = await client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": f"Org Alpha {suffix}", "slug": f"org-alpha-{suffix}"},
    )
    assert org_response.status_code == 201, org_response.text
    return {"Authorization": f"Bearer {token}", "X-Organization-Id": org_response.json()["id"]}


@pytest_asyncio.fixture
async def tenant_b_headers(client: AsyncClient) -> dict[str, str]:
    suffix = uuid4().hex[:12]
    email = f"owner_b_{suffix}@ozones.test"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Owner B"},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    org_response = await client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": f"Org Beta {suffix}", "slug": f"org-beta-{suffix}"},
    )
    assert org_response.status_code == 201, org_response.text
    return {"Authorization": f"Bearer {token}", "X-Organization-Id": org_response.json()["id"]}
