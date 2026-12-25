"""JWT creation and verification helpers."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from app.config.settings import get_settings
from app.core.exceptions import AuthenticationError

try:
    import jwt
    from jwt import InvalidTokenError

    _JWT_AVAILABLE = True
except ImportError:  # pragma: no cover
    jwt = None  # type: ignore[assignment]
    InvalidTokenError = Exception  # type: ignore[assignment,misc]
    _JWT_AVAILABLE = False


def create_access_token(
    subject_user_id: UUID,
    session_id: UUID,
    organization_id: UUID | None = None,
    is_superadmin: bool = False,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, str, datetime]:
    """Return (encoded_jwt, jti, expires_at)."""
    if not _JWT_AVAILABLE or jwt is None:
        raise RuntimeError("PyJWT must be installed to issue tokens.")
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    jti = str(uuid4())
    payload: dict[str, Any] = {
        "sub": str(subject_user_id),
        "sid": str(session_id),
        "jti": jti,
        "type": "access",
        "superadmin": is_superadmin,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    if organization_id is not None:
        payload["org_id"] = str(organization_id)
    if extra_claims:
        payload.update(extra_claims)
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, expires_at


def decode_access_token(token: str) -> dict[str, Any]:
    if not _JWT_AVAILABLE or jwt is None:
        raise RuntimeError("PyJWT must be installed to verify tokens.")
    settings = get_settings()
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "sid", "jti", "exp", "type"]},
        )
    except InvalidTokenError as exc:
        raise AuthenticationError("Invalid or expired access token.", code="INVALID_TOKEN") from exc
    if payload.get("type") != "access":
        raise AuthenticationError("Unexpected token type.", code="INVALID_TOKEN_TYPE")
    return payload
