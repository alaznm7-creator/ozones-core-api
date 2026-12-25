"""Distributed Redis sliding-window rate limiter with per-key limits and fail-closed policy on sensitive routes."""

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from fastapi import Request

from app.modules.rate_limiting.api_key_limits import build_rate_limit_bucket
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local clear_before = now - window
redis.call('ZREMRANGEBYSCORE', key, 0, clear_before)
local current = redis.call('ZCARD', key)
if current >= limit then
    return 0
end
redis.call('ZADD', key, now, ARGV[4])
redis.call('PEXPIRE', key, window)
return 1
"""

SENSITIVE_RATE_LIMIT_PREFIXES = (
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/reset-password",
    "/api/v1/billing/payments",
)


def is_sensitive_rate_limit_path(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in SENSITIVE_RATE_LIMIT_PREFIXES)


class RedisRateLimiter:
    def __init__(self, redis_client: Any) -> None:
        self._redis = redis_client

    async def allow(self, bucket_key: str, limit: int, window_seconds: int = 60) -> bool:
        now_ms = int(time.time() * 1000)
        window_ms = window_seconds * 1000
        member = f"{now_ms}-{uuid4().hex}"
        result = await self._redis.eval(
            SLIDING_WINDOW_LUA,
            1,
            f"rl:{bucket_key}",
            now_ms,
            window_ms,
            limit,
            member,
        )
        return bool(int(result) == 1)


async def evaluate_rate_limit(
    *,
    path: str,
    bucket_key: str,
    limit: int,
    redis_client: Any | None,
    window_seconds: int = 60,
) -> tuple[bool, int, str]:
    """Return (allowed, http_status_if_denied, error_code_if_denied).

    Enforces Fail-Closed (503) on sensitive routes when Redis is missing OR raises an error.
    """
    sensitive = is_sensitive_rate_limit_path(path)
    if redis_client is None:
        if sensitive:
            return False, 503, "RATE_LIMIT_UNAVAILABLE"
        return True, 200, ""

    limiter = RedisRateLimiter(redis_client)
    try:
        allowed = await limiter.allow(bucket_key, limit=limit, window_seconds=window_seconds)
    except Exception as exc:
        if sensitive:
            logger.error(
                "Rate limiter Redis error on sensitive route %s (failing closed): %s",
                path,
                type(exc).__name__,
            )
            return False, 503, "RATE_LIMIT_UNAVAILABLE"
        logger.warning(
            "Rate limiter Redis error on non-sensitive route %s (failing open): %s",
            path,
            type(exc).__name__,
        )
        return True, 200, ""

    if not allowed:
        return False, 429, "RATE_LIMIT_EXCEEDED"
    return True, 200, ""


LimitResolverFn = Callable[[Request], Awaitable[int | None]]


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Apply Redis sliding-window rate limiting with per-API-key limit resolution and fail-closed sensitive policy."""

    def __init__(
        self,
        app,
        default_limit_per_minute: int = 120,
        enabled: bool = True,
        limit_resolver: LimitResolverFn | None = None,
    ) -> None:
        super().__init__(app)
        self.default_limit_per_minute = default_limit_per_minute
        self.enabled = enabled
        self.limit_resolver = limit_resolver

    async def dispatch(self, request: Request, call_next):
        path = request.url.path.rstrip("/") or "/"
        if not self.enabled or path.endswith(("/health/live", "/health/ready", "/metrics")):
            return await call_next(request)

        api_key = request.headers.get("X-API-Key")
        client_host = request.client.host if request.client else "unknown"
        bucket = build_rate_limit_bucket(api_key, client_host)

        # Resolve the stored APIKey.rate_limit_per_minute value BEFORE checking Redis.
        effective_limit = self.default_limit_per_minute
        resolver = self.limit_resolver or getattr(request.app.state, "rate_limit_resolver", None)
        if resolver is not None:
            try:
                resolved = await resolver(request)
            except Exception as exc:
                # Without the key-specific limit we cannot safely continue this request.
                # Do not log headers, hashes, or other request secrets.
                logger.error(
                    "API key rate-limit resolution failed on %s (%s)",
                    request.url.path,
                    type(exc).__name__,
                )
                return JSONResponse(
                    status_code=503,
                    content={
                        "error": {
                            "code": "API_KEY_RATE_LIMIT_UNAVAILABLE",
                            "message": "Service temporarily unavailable.",
                        }
                    },
                    headers={"Retry-After": "10"},
                )
            if resolved is not None and resolved > 0:
                effective_limit = int(resolved)

        redis_client = getattr(request.app.state, "redis_client", None)
        allowed, status_code, error_code = await evaluate_rate_limit(
            path=request.url.path,
            bucket_key=bucket,
            limit=effective_limit,
            redis_client=redis_client,
            window_seconds=60,
        )
        if not allowed:
            retry_after = "10" if status_code == 503 else "60"
            message = (
                "Service temporarily unavailable."
                if status_code == 503
                else "Too many requests."
            )
            return JSONResponse(
                status_code=status_code,
                content={"error": {"code": error_code, "message": message}},
                headers={"Retry-After": retry_after},
            )
        return await call_next(request)
