"""Pure API key validation rules (revocation, expiry, tenant match, never exposes raw secrets)."""

from datetime import datetime, timezone
from typing import Any

from app.core.exceptions import AuthenticationError, ForbiddenError


def validate_api_key_record(
    api_key: Any | None,
    requested_org_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validate an APIKey ORM-like record and return safe non-secret metadata."""
    if api_key is None:
        raise AuthenticationError("Invalid API key.", code="INVALID_API_KEY")
    if getattr(api_key, "revoked_at", None) is not None:
        raise AuthenticationError("API key has been revoked.", code="API_KEY_REVOKED")

    current_time = now or datetime.now(timezone.utc)
    expires_at = getattr(api_key, "expires_at", None)
    if expires_at is not None and expires_at <= current_time:
        raise AuthenticationError("API key has expired.", code="API_KEY_EXPIRED")

    org_id = str(api_key.organization_id)
    if requested_org_id and org_id != str(requested_org_id).strip():
        raise ForbiddenError(
            "API key does not belong to the requested organization.",
            code="TENANT_ACCESS_DENIED",
        )

    scopes = frozenset(str(s) for s in (getattr(api_key, "scopes_json", None) or []))
    return {
        "organization_id": api_key.organization_id,
        "created_by_user_id": getattr(api_key, "created_by_user_id", None) or api_key.id,
        "scopes": scopes,
        "rate_limit_per_minute": getattr(api_key, "rate_limit_per_minute", None),
        "key_prefix": getattr(api_key, "key_prefix", None),
    }
