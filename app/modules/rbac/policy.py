"""Pure RBAC permission matching and escalation guards (zero database dependencies)."""

from collections.abc import Iterable

from app.core.exceptions import ForbiddenError


def has_permission(granted_permissions: Iterable[str], required: str, is_superadmin: bool = False) -> bool:
    """Return True if granted permissions satisfy required permission code (supports '*' and 'domain:*')."""
    if is_superadmin:
        return True
    granted = set(granted_permissions)
    if "*" in granted or required in granted:
        return True
    if ":" in required:
        domain = required.split(":", 1)[0]
        if f"{domain}:*" in granted:
            return True
    return False


def assert_no_privilege_escalation(
    actor_permissions: frozenset[str],
    requested_codes: list[str],
    is_superadmin: bool = False,
) -> None:
    """Prevent non-superadmin actors from granting permissions they do not hold."""
    if is_superadmin:
        return
    for code in requested_codes:
        if not has_permission(actor_permissions, code, is_superadmin=False):
            raise ForbiddenError(
                f"Cannot grant permission '{code}' that you do not possess.",
                code="PRIVILEGE_ESCALATION_BLOCKED",
            )
