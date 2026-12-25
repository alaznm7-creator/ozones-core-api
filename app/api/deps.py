"""Shared FastAPI dependencies for JWT & API Key authentication, verified tenant resolution, and RBAC."""

from collections.abc import Callable
from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, BadRequestError, ForbiddenError
from app.core.logging import tenant_id_ctx
from app.core.tenant import TenantContext
from app.database.session import (
    apply_platform_admin_rls_context,
    apply_tenant_rls_context,
    get_db_session,
)
from app.modules.api_keys.auth import validate_api_key_record
from app.modules.auth.models import UserSession
from app.modules.organizations.models import Organization, OrganizationMembership
from app.modules.platform.models import APIKey
from app.modules.rbac.models import Permission, RolePermission, UserRole
from app.modules.rbac.policy import has_permission
from app.modules.users.models import User
from app.security.crypto import hash_token
from app.security.jwt import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_auth_claims(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Missing or invalid Authorization header.")
    return decode_access_token(credentials.credentials)


async def get_current_user(
    claims: dict = Depends(get_current_auth_claims),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    try:
        user_id = UUID(str(claims["sub"]))
        session_id = UUID(str(claims["sid"]))
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Malformed token claims.") from exc

    user_result = await session.execute(
        select(User).where(User.id == user_id, User.deleted_at.is_(None))
    )
    user = user_result.scalar_one_or_none()
    if user is None or user.status != "active":
        raise AuthenticationError("User account is inactive or does not exist.")

    sess_result = await session.execute(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
    )
    if sess_result.scalar_one_or_none() is None:
        raise AuthenticationError("Session has been revoked.", code="SESSION_REVOKED")

    return user


async def get_current_session_id(claims: dict = Depends(get_current_auth_claims)) -> UUID:
    try:
        return UUID(str(claims["sid"]))
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Malformed session identifier.") from exc


async def resolve_api_key_tenant(
    raw_api_key: str,
    x_organization_id: str | None,
    session: AsyncSession,
) -> TenantContext:
    """Authenticate an organization-scoped API key via SHA-256 hash and enforce expiry/revocation."""
    key_hash = hash_token(raw_api_key.strip())
    if x_organization_id:
        try:
            org_id_hint = UUID(str(x_organization_id))
            await apply_tenant_rls_context(session, org_id_hint)
        except ValueError as exc:
            raise BadRequestError("Invalid X-Organization-Id format.", code="INVALID_TENANT_ID") from exc

    res = await session.execute(select(APIKey).where(APIKey.key_hash == key_hash))
    api_key = res.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    validated = validate_api_key_record(api_key, requested_org_id=x_organization_id, now=now)

    await apply_tenant_rls_context(session, validated["organization_id"])
    tenant_id_ctx.set(str(validated["organization_id"]))
    api_key.last_used_at = now
    await session.flush()

    return TenantContext(
        user_id=validated["created_by_user_id"],
        organization_id=validated["organization_id"],
        role_ids=(),
        permissions=validated["scopes"],
        is_superadmin=False,
        auth_method="api_key",
    )


async def get_tenant_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_organization_id: str | None = Header(default=None, alias="X-Organization-Id"),
    session: AsyncSession = Depends(get_db_session),
) -> TenantContext:
    """Resolve and strictly verify active tenant membership via JWT or X-API-Key, then bind RLS."""
    if x_api_key:
        return await resolve_api_key_tenant(x_api_key, x_organization_id, session)

    claims = await get_current_auth_claims(credentials)
    user = await get_current_user(claims=claims, session=session)

    raw_org_id = x_organization_id or claims.get("org_id")
    if not raw_org_id:
        raise BadRequestError(
            "Organization context is required via X-Organization-Id header.",
            code="TENANT_REQUIRED",
        )
    try:
        org_id = UUID(str(raw_org_id))
    except ValueError as exc:
        raise BadRequestError("Invalid X-Organization-Id format.", code="INVALID_TENANT_ID") from exc

    org_result = await session.execute(
        select(Organization).where(
            Organization.id == org_id,
            Organization.deleted_at.is_(None),
            Organization.status == "active",
        )
    )
    org = org_result.scalar_one_or_none()
    if org is None:
        raise ForbiddenError("Access to this organization is denied.", code="TENANT_ACCESS_DENIED")

    # Bind PostgreSQL transaction-local tenant ID BEFORE querying RLS-protected membership/RBAC tables.
    # Membership is still strictly verified immediately below before granting TenantContext.
    await apply_tenant_rls_context(session, org_id)
    tenant_id_ctx.set(str(org_id))

    if not user.is_superadmin:
        membership_result = await session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.status == "active",
            )
        )
        if membership_result.scalar_one_or_none() is None:
            raise ForbiddenError(
                "You are not an active member of this organization.",
                code="TENANT_ACCESS_DENIED",
            )

    roles_result = await session.execute(
        select(UserRole.role_id).where(
            UserRole.organization_id == org_id,
            UserRole.user_id == user.id,
        )
    )
    role_ids = tuple(roles_result.scalars().all())

    permissions: frozenset[str] = frozenset()
    if role_ids:
        perms_result = await session.execute(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id.in_(role_ids))
        )
        permissions = frozenset(perms_result.scalars().all())

    return TenantContext(
        user_id=user.id,
        organization_id=org_id,
        role_ids=role_ids,
        permissions=permissions,
        is_superadmin=user.is_superadmin,
        auth_method="jwt",
    )


def require_permission(permission_code: str) -> Callable:
    """Dependency factory enforcing RBAC permission inside the verified TenantContext."""

    async def _checker(ctx: TenantContext = Depends(get_tenant_context)) -> TenantContext:
        if not has_permission(ctx.permissions, permission_code, is_superadmin=ctx.is_superadmin):
            raise ForbiddenError(
                f"Missing required permission: {permission_code}",
                code="PERMISSION_DENIED",
            )
        return ctx

    return _checker


async def require_superadmin(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    if not user.is_superadmin:
        raise ForbiddenError("Superadmin privileges required.", code="SUPERADMIN_REQUIRED")
    # The flag is transaction-local and is set only after the authenticated
    # user's persisted superadmin status has been verified server-side.
    await apply_platform_admin_rls_context(session)
    return user
