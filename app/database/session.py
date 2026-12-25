"""Async SQLAlchemy engine, session factory, and tenant RLS helpers."""

from collections.abc import AsyncGenerator
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config.settings import get_settings

_settings = get_settings()

engine = create_async_engine(
    _settings.DATABASE_URL,
    echo=_settings.DB_ECHO,
    pool_size=max(1, _settings.DB_POOL_SIZE),
    max_overflow=max(0, _settings.DB_MAX_OVERFLOW),
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

# Compatibility alias for background workers and older integration points.
AsyncSessionFactory = AsyncSessionLocal


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def apply_tenant_rls_context(session: AsyncSession, organization_id: UUID) -> None:
    """Bind current tenant UUID to PostgreSQL transaction-local setting for RLS."""
    if _settings.ENABLE_POSTGRES_RLS:
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": str(organization_id)},
        )


async def apply_platform_admin_rls_context(session: AsyncSession) -> None:
    """Enable cross-tenant RLS policies only after server-side superadmin validation."""
    if _settings.ENABLE_POSTGRES_RLS:
        await session.execute(text("SELECT set_config('app.is_platform_admin', 'true', true)"))
