"""API key rate-limit bucket hashing and short-TTL limit cache for RateLimitMiddleware."""

import hashlib
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request

from app.security.crypto import hash_token

APIKeyLimitLookupFn = Callable[[str], Awaitable[int | None]]


def build_rate_limit_bucket(api_key: str | None, client_host: str) -> str:
    """Build a stable, non-reversible Redis rate-limit bucket key.

    Uses SHA-256 hashing so neither the raw API key nor any sensitive prefix appears in Redis keys or logs.
    """
    if api_key and api_key.strip():
        digest = hashlib.sha256(api_key.strip().encode("utf-8")).hexdigest()[:24]
        return f"keyhash:{digest}"
    safe_host = (client_host or "unknown").strip()[:64]
    return f"ip:{safe_host}"


class APIKeyRateLimitCache:
    """Short-TTL cache mapping SHA-256 key_hash -> rate_limit_per_minute with explicit invalidation."""

    def __init__(self, ttl_seconds: int = 30) -> None:
        self.ttl_seconds = max(1, int(ttl_seconds))
        self._entries: dict[str, tuple[int | None, float]] = {}

    def get(self, key_hash: str, now: float | None = None) -> tuple[bool, int | None]:
        """Return (cache_hit, limit_per_minute)."""
        entry = self._entries.get(key_hash)
        if entry is None:
            return False, None
        limit, expires_at = entry
        current = time.monotonic() if now is None else now
        if current >= expires_at:
            self._entries.pop(key_hash, None)
            return False, None
        return True, limit

    def set(self, key_hash: str, limit_per_minute: int | None, now: float | None = None) -> None:
        current = time.monotonic() if now is None else now
        self._entries[key_hash] = (limit_per_minute, current + self.ttl_seconds)

    def invalidate(self, key_hash: str) -> None:
        self._entries.pop(key_hash, None)

    def clear(self) -> None:
        self._entries.clear()


# Shared module-level cache invalidated on API key revoke/rotate.
api_key_limit_cache = APIKeyRateLimitCache(ttl_seconds=30)


async def _default_db_api_key_limit_lookup(key_hash: str) -> int | None:
    """Fetch rate_limit_per_minute for an active, non-revoked, non-expired API key by hash."""
    from datetime import datetime, timezone

    from sqlalchemy import select, text

    from app.database.session import AsyncSessionLocal
    from app.modules.platform.models import APIKey

    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as session:
        # A narrow transaction-local RLS policy allows resolving exactly one key hash
        # before an organization context is available. The policy returns no other key.
        await session.execute(
            text("SELECT set_config('app.api_key_lookup_hash', :key_hash, true)"),
            {"key_hash": key_hash},
        )
        res = await session.execute(
            select(APIKey.rate_limit_per_minute).where(
                APIKey.key_hash == key_hash,
                APIKey.revoked_at.is_(None),
                (APIKey.expires_at.is_(None) | (APIKey.expires_at > now)),
            )
        )
        return res.scalar_one_or_none()


def create_api_key_limit_resolver(
    default_limit: int,
    *,
    cache: APIKeyRateLimitCache | None = None,
    lookup_fn: APIKeyLimitLookupFn | None = None,
) -> Callable[[Request], Awaitable[int | None]]:
    """Build a RateLimitMiddleware limit_resolver that resolves API key limits BEFORE route dependencies."""
    active_cache = cache if cache is not None else api_key_limit_cache
    active_lookup = lookup_fn or _default_db_api_key_limit_lookup

    async def _resolve(request: Request) -> int | None:
        raw_key = request.headers.get("X-API-Key")
        if not raw_key or not raw_key.strip():
            return default_limit
        key_hash = hash_token(raw_key.strip())
        hit, cached_limit = active_cache.get(key_hash)
        if hit:
            return cached_limit if (cached_limit is not None and cached_limit > 0) else default_limit

        app_lookup = getattr(request.app.state, "api_key_limit_lookup", None) or active_lookup
        resolved_limit = await app_lookup(key_hash)
        active_cache.set(key_hash, resolved_limit)
        if resolved_limit is not None and resolved_limit > 0:
            return int(resolved_limit)
        return default_limit

    return _resolve
