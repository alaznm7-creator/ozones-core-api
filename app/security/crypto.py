"""Cryptographic primitives: Argon2id password hashing, SHA-256 token hashing, API keys, HMAC."""

import hashlib
import hmac
import secrets
import time
from pathlib import Path

try:
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError

    _ph = PasswordHasher()
    _ARGON2_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback only for minimal sandboxes
    _ph = None
    VerifyMismatchError = Exception  # type: ignore[assignment,misc]
    _ARGON2_AVAILABLE = False


def hash_password(plain_password: str) -> str:
    """Hash a password using Argon2id."""
    if not _ARGON2_AVAILABLE or _ph is None:
        raise RuntimeError("argon2-cffi must be installed to hash passwords in production.")
    return _ph.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    if not _ARGON2_AVAILABLE or _ph is None:
        raise RuntimeError("argon2-cffi must be installed to verify passwords in production.")
    try:
        return bool(_ph.verify(password_hash, plain_password))
    except VerifyMismatchError:
        return False


def hash_token(raw_token: str) -> str:
    """One-way SHA-256 hash for refresh tokens, verification tokens, and API keys."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def generate_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def generate_api_key(prefix: str = "oz_live_") -> tuple[str, str, str]:
    """Return (raw_key, key_prefix, sha256_hash). Raw key is shown once and never stored."""
    secret_part = secrets.token_urlsafe(32)
    raw_key = f"{prefix}{secret_part}"
    visible_prefix = raw_key[: len(prefix) + 8]
    return raw_key, visible_prefix, hash_token(raw_key)


def sign_webhook_payload(secret: str, payload: bytes, timestamp: int | None = None) -> tuple[str, int]:
    """Compute HMAC-SHA256 webhook signature over '<timestamp>.<payload>'."""
    ts = int(time.time()) if timestamp is None else timestamp
    signed_content = f"{ts}.".encode("utf-8") + payload
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}", ts


def verify_webhook_signature(
    secret: str,
    payload: bytes,
    signature_header: str,
    tolerance_seconds: int = 300,
    now: int | None = None,
) -> bool:
    """Verify HMAC-SHA256 webhook signature and enforce replay tolerance window."""
    parts: dict[str, str] = {}
    for item in signature_header.split(","):
        if "=" not in item:
            return False
        k, v = item.split("=", 1)
        parts[k.strip()] = v.strip()

    ts_raw = parts.get("t")
    sig = parts.get("v1")
    if not ts_raw or not sig:
        return False
    try:
        ts = int(ts_raw)
    except ValueError:
        return False

    current_ts = int(time.time()) if now is None else now
    if abs(current_ts - ts) > tolerance_seconds:
        return False

    expected_header, _ = sign_webhook_payload(secret, payload, timestamp=ts)
    expected_sig = expected_header.split("v1=", 1)[1]
    return constant_time_equals(sig, expected_sig)


def safe_join_path(base_dir: Path, relative_path: str) -> Path:
    """Prevent path traversal when resolving tenant storage keys."""
    if "\x00" in relative_path or relative_path.startswith(("/", "\\")):
        raise ValueError("Invalid storage path.")
    base_resolved = base_dir.resolve()
    target = (base_resolved / relative_path).resolve()
    if base_resolved not in target.parents and target != base_resolved:
        raise ValueError("Path traversal detected.")
    return target
