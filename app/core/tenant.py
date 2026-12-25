"""Tenant context dataclass propagated through request lifecycle."""

from dataclasses import dataclass, field
from uuid import UUID


@dataclass(frozen=True)
class TenantContext:
    user_id: UUID
    organization_id: UUID
    role_ids: tuple[UUID, ...] = ()
    permissions: frozenset[str] = field(default_factory=frozenset)
    is_superadmin: bool = False
    auth_method: str = "jwt"  # jwt | api_key
    api_key_id: UUID | None = None
