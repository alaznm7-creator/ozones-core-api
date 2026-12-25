"""Pure security policy rules for brute-force lockout and refresh token reuse detection."""

from datetime import datetime, timedelta, timezone


def compute_lockout_state(
    failed_attempts: int,
    max_attempts: int,
    lockout_minutes: int,
    now: datetime | None = None,
) -> tuple[int, datetime | None]:
    """Increment failed attempts and return (new_count, locked_until_or_none)."""
    current = now or datetime.now(timezone.utc)
    new_count = failed_attempts + 1
    if new_count >= max_attempts:
        return new_count, current + timedelta(minutes=lockout_minutes)
    return new_count, None


def is_account_locked(locked_until: datetime | None, now: datetime | None = None) -> bool:
    if locked_until is None:
        return False
    current = now or datetime.now(timezone.utc)
    return current < locked_until


def classify_refresh_reuse(
    used_at: datetime | None,
    revoked_at: datetime | None,
    expires_at: datetime,
    grace_seconds: int = 5,
    now: datetime | None = None,
) -> str:
    """Return 'valid' | 'expired' | 'revoked' | 'grace' | 'reuse_detected'."""
    current = now or datetime.now(timezone.utc)
    if revoked_at is not None:
        return "revoked"
    if current >= expires_at:
        return "expired"
    if used_at is not None:
        elapsed = (current - used_at).total_seconds()
        if elapsed <= grace_seconds:
            return "grace"
        return "reuse_detected"
    return "valid"
