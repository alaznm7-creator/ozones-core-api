"""FastAPI router for RBAC management."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_context, require_permission
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.auth.schemas import MessageResponse
from app.modules.rbac.schemas import (
    PermissionOut,
    RoleAssignRequest,
    RoleCreateRequest,
    RoleOut,
    RoleUpdateRequest,
)
from app.modules.rbac.service import RBACService

router = APIRouter(prefix="/rbac", tags=["RBAC"])


@router.get("/permissions", response_model=list[PermissionOut])
async def list_permissions(
    ctx: TenantContext = Depends(require_permission("roles:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[PermissionOut]:
    perms = await RBACService(session).list_permissions(include_system=ctx.is_superadmin)
    return [PermissionOut.model_validate(p) for p in perms]


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(
    ctx: TenantContext = Depends(require_permission("roles:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[RoleOut]:
    return await RBACService(session).list_roles(ctx)


@router.post("/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
async def create_role(
    payload: RoleCreateRequest,
    ctx: TenantContext = Depends(require_permission("roles:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> RoleOut:
    return await RBACService(session).create_role(ctx, payload)


@router.patch("/roles/{role_id}", response_model=RoleOut)
async def update_role(
    role_id: UUID,
    payload: RoleUpdateRequest,
    ctx: TenantContext = Depends(require_permission("roles:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> RoleOut:
    return await RBACService(session).update_role(ctx, role_id, payload)


@router.delete("/roles/{role_id}", response_model=MessageResponse)
async def delete_role(
    role_id: UUID,
    ctx: TenantContext = Depends(require_permission("roles:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await RBACService(session).delete_role(ctx, role_id)
    return MessageResponse(message="Role deleted.")


@router.post("/members/{user_id}/roles", response_model=MessageResponse)
async def assign_member_role(
    user_id: UUID,
    payload: RoleAssignRequest,
    ctx: TenantContext = Depends(require_permission("roles:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await RBACService(session).assign_role_to_member(ctx, user_id, payload.role_id)
    return MessageResponse(message="Role assigned.")


@router.delete("/members/{user_id}/roles/{role_id}", response_model=MessageResponse)
async def revoke_member_role(
    user_id: UUID,
    role_id: UUID,
    ctx: TenantContext = Depends(require_permission("roles:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await RBACService(session).revoke_role_from_member(ctx, user_id, role_id)
    return MessageResponse(message="Role revoked.")
