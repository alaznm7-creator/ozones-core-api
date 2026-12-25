"""Application lifespan management for Redis and ARQ runtime resources."""

import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

logger = logging.getLogger(__name__)

RedisFactory = Callable[[str], Any]
ArqFactory = Callable[[str], Awaitable[Any]]


async def _default_redis_factory(redis_url: str) -> Any:
    import redis.asyncio as aioredis

    return aioredis.from_url(redis_url, encoding="utf-8", decode_responses=False)


async def _default_arq_factory(redis_url: str) -> Any:
    from arq import create_pool
    from arq.connections import RedisSettings

    return await create_pool(RedisSettings.from_dsn(redis_url))


async def init_runtime_resources(
    app: FastAPI,
    redis_url: str,
    *,
    redis_factory: RedisFactory | None = None,
    arq_factory: ArqFactory | None = None,
    strict: bool = False,
) -> dict[str, bool]:
    """Initialize Redis client and ARQ pool once on app.state with clean rollback on failure."""
    # Avoid leaking duplicate connections on repeated startup calls.
    await close_runtime_resources(app)

    status = {"redis_connected": False, "arq_connected": False}
    app.state.runtime_status = status.copy()
    redis_client = None
    arq_pool = None

    try:
        rf = redis_factory or _default_redis_factory
        candidate = rf(redis_url)
        redis_client = await candidate if hasattr(candidate, "__await__") else candidate
        redis_ping = getattr(redis_client, "ping", None)
        if not callable(redis_ping):
            raise RuntimeError("Redis client does not expose ping(); readiness cannot be verified.")
        await redis_ping()
        app.state.redis_client = redis_client
        status["redis_connected"] = True
    except Exception as exc:
        logger.error("Failed to initialize Redis client (%s)", type(exc).__name__)
        if redis_client is not None:
            await _safe_close(redis_client)
        app.state.redis_client = None
        app.state.arq_pool = None
        app.state.runtime_status = status.copy()
        if strict:
            raise
        return status

    try:
        af = arq_factory or _default_arq_factory
        arq_pool = await af(redis_url)
        arq_ping = getattr(arq_pool, "ping", None)
        if not callable(arq_ping):
            raise RuntimeError("ARQ pool does not expose ping(); readiness cannot be verified.")
        await arq_ping()
        app.state.arq_pool = arq_pool
        status["arq_connected"] = True
    except Exception as exc:
        logger.error("Failed to initialize ARQ pool (%s)", type(exc).__name__)
        if arq_pool is not None:
            await _safe_close(arq_pool)
        app.state.arq_pool = None
        # In non-strict mode HTTP may start but readiness remains false; strict mode rolls back.
        if strict:
            await close_runtime_resources(app)
            raise

    app.state.runtime_status = status.copy()
    return status


async def _safe_close(resource: Any) -> None:
    if resource is None:
        return
    for method_name in ("close", "aclose"):
        method = getattr(resource, method_name, None)
        if callable(method):
            result = method()
            if hasattr(result, "__await__"):
                await result
            break


async def close_runtime_resources(app: FastAPI) -> None:
    """Idempotently close ARQ pool and Redis client attached to app.state."""
    arq_pool = getattr(app.state, "arq_pool", None)
    redis_client = getattr(app.state, "redis_client", None)
    app.state.arq_pool = None
    app.state.redis_client = None
    app.state.runtime_status = {"redis_connected": False, "arq_connected": False}

    if arq_pool is not None:
        try:
            await _safe_close(arq_pool)
        except Exception as exc:
            logger.warning("Error closing ARQ pool (%s)", type(exc).__name__)

    if redis_client is not None:
        try:
            await _safe_close(redis_client)
        except Exception as exc:
            logger.warning("Error closing Redis client (%s)", type(exc).__name__)


def create_app_lifespan(
    redis_url: str,
    *,
    redis_factory: RedisFactory | None = None,
    arq_factory: ArqFactory | None = None,
    strict: bool = False,
):
    """Build a FastAPI lifespan context manager for Redis and ARQ startup/shutdown."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await init_runtime_resources(
            app,
            redis_url,
            redis_factory=redis_factory,
            arq_factory=arq_factory,
            strict=strict,
        )
        try:
            yield
        finally:
            await close_runtime_resources(app)

    return lifespan
