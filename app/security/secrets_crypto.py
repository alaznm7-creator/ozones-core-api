"""Envelope encryption for secrets at rest using Fernet/MultiFernet (supports zero-downtime key rotation)."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.exceptions import AuthenticationError


def derive_fernet_key(raw_secret: str) -> bytes:
    """Derive a valid 32-byte urlsafe base64 Fernet key from an arbitrary secret or pass through valid Fernet keys."""
    candidate = raw_secret.strip().encode("utf-8")
    try:
        # Accept directly if caller already supplied a valid 44-char Fernet key.
        Fernet(candidate)
        return candidate
    except Exception:
        digest = hashlib.sha256(candidate).digest()
        return base64.urlsafe_b64encode(digest)


def build_multi_fernet(keys_csv: str) -> MultiFernet:
    """Build MultiFernet from comma-separated keys (first key encrypts; all keys decrypt)."""
    raw_keys = [k.strip() for k in keys_csv.split(",") if k.strip()]
    if not raw_keys:
        raise ValueError("At least one encryption key must be provided.")
    fernets = [Fernet(derive_fernet_key(k)) for k in raw_keys]
    return MultiFernet(fernets)


def encrypt_secret(plaintext: str, keys_csv: str) -> str:
    mf = build_multi_fernet(keys_csv)
    return mf.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str, keys_csv: str) -> str:
    mf = build_multi_fernet(keys_csv)
    try:
        return mf.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise AuthenticationError(
            "Unable to decrypt secret with configured encryption keys.",
            code="SECRET_DECRYPTION_FAILED",
        ) from exc


def rotate_secret_ciphertext(ciphertext: str, keys_csv: str) -> str:
    """Re-encrypt ciphertext under the newest (first) key without ever persisting plaintext."""
    mf = build_multi_fernet(keys_csv)
    try:
        return mf.rotate(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise AuthenticationError(
            "Unable to rotate secret: ciphertext does not match any active key.",
            code="SECRET_ROTATION_FAILED",
        ) from exc
