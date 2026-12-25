"""Pure file upload validation helpers (MIME allowlist, size limit, safe tenant storage key)."""

from pathlib import Path
from uuid import UUID, uuid4

from app.core.exceptions import BadRequestError

ALLOWED_MIME_TYPES: frozenset[str] = frozenset(
    {
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/webp",
        "text/plain",
        "text/csv",
        "application/json",
    }
)


def sanitize_filename(raw_filename: str) -> str:
    """Strip directory components and reject null bytes."""
    if "\x00" in raw_filename:
        raise BadRequestError("Invalid filename.", code="INVALID_FILENAME")
    name = Path(raw_filename.replace("\\", "/")).name.strip()
    if not name or name in (".", ".."):
        raise BadRequestError("Invalid filename.", code="INVALID_FILENAME")
    return name[:200]


def validate_upload(content_type: str, size_bytes: int, max_size_bytes: int) -> str:
    """Enforce MIME allowlist and maximum file size."""
    normalized_mime = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized_mime not in ALLOWED_MIME_TYPES:
        raise BadRequestError(
            f"File content type '{normalized_mime}' is not allowed.",
            code="UNSUPPORTED_FILE_TYPE",
        )
    if size_bytes <= 0:
        raise BadRequestError("Uploaded file is empty.", code="EMPTY_FILE")
    if size_bytes > max_size_bytes:
        raise BadRequestError(
            f"File exceeds maximum allowed size of {max_size_bytes} bytes.",
            code="FILE_TOO_LARGE",
        )
    return normalized_mime


def build_storage_key(organization_id: UUID, original_filename: str) -> str:
    """Generate an unpredictable tenant-scoped storage key preventing collisions and traversal."""
    safe_name = sanitize_filename(original_filename)
    ext = Path(safe_name).suffix.lower()
    if len(ext) > 12 or not all(ch.isalnum() or ch == "." for ch in ext):
        ext = ""
    return f"{organization_id}/{uuid4().hex}{ext}"
