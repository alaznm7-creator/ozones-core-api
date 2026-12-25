"""RBAC service enforcing anti-privilege-escalation rules."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.tenant import TenantContext
from app.modules.organizations.models import OrganizationMembership
from app.modules.rbac.models import Role
from app.modules.rbac.policy import assert_no_privilege_escalation
from app.modules.rbac.repository import RBACRepository
from app.modules.rbac.schemas import RoleCreateRequest, RoleOut, RoleUpdateRequest


class RBACService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = RBACRepository(session)

    async def list_permissions(self, include_system: bool = False):
        scope = None if include_system else "organization"
        return await self.repo.list_permissions(scope=scope)

    async def list_roles(self, ctx: TenantContext) -> list[RoleOut]:
        roles = await self.repo.list_org_roles(ctx.organization_id)
        out: list[RoleOut] = []
        for role in roles:
            codes = await self.repo.get_role_permission_codes(role.id)
            out.append(
                RoleOut(
                    id=role.id,
                    organization_id=role.organization_id,
                    name=role.name,
                    description=role.description,
                    is_system=role.is_system,
                    permission_codes=codes,
                )
            )
        return out

    async def create_role(self, ctx: TenantContext, payload: RoleCreateRequest) -> RoleOut:
        assert_no_privilege_escalation(
            ctx.permissions, payload.permission_codes, is_superadmin=ctx.is_superadmin
        )
        existing = await self.repo.get_role_by_name(ctx.organization_id, payload.name.strip())
        if existing is not None:
            raise ConflictError("Role name already exists in this organization.", code="ROLE_EXISTS")

        perms = await self.repo.get_permissions_by_codes(payload.permission_codes)
        if not ctx.is_superadmin and any(p.scope == "system" for p in perms):
            raise ForbiddenError("Cannot assign system-scoped permissions.", code="PRIVILEGE_ESCALATION_BLOCKED")

        role = Role(
            organization_id=ctx.organization_id,
            name=payload.name.strip(),
            description=payload.description,
            is_system=False,
        )
        self.session.add(role)
        await self.session.flush()
        await self.repo.replace_role_permissions(role.id, [p.id for p in perms])
        await self.session.commit()
        return RoleOut(
            id=role.id,
            organization_id=role.organization_id,
            name=role.name,
            description=role.description,
            is_system=role.is_system,
            permission_codes=sorted(p.code for p in perms),
        )

    async def update_role(self, ctx: TenantContext, role_id: UUID, payload: RoleUpdateRequest) -> RoleOut:
        role = await self.repo.get_org_role(ctx.organization_id, role_id)
        if role is None:
            raise NotFoundError("Role not found.")
        if role.is_system:
            raise ForbiddenError("System roles cannot be modified.", code="SYSTEM_ROLE_IMMUTABLE")

        if payload.name is not None:
            role.name = payload.name.strip()
        if payload.description is not None:
            role.description = payload.description
        if payload.permission_codes is not None:
            assert_no_privilege_escalation(
                ctx.permissions, payload.permission_codes, is_superadmin=ctx.is_superadmin
            )
            perms = await self.repo.get_permissions_by_codes(payload.permission_codes)
            await self.repo.replace_role_permissions(role.id, [p.id for p in perms])

        await self.session.commit()
        codes = await self.repo.get_role_permission_codes(role.id)
        return RoleOut(
            id=role.id,
            organization_id=role.organization_id,
            name=role.name,
            description=role.description,
            is_system=role.is_system,
            permission_codes=codes,
        )

    async def delete_role(self, ctx: TenantContext, role_id: UUID) -> None:
        role = await self.repo.get_org_role(ctx.organization_id, role_id)
        if role is None:
            raise NotFoundError("Role not found.")
        if role.is_system:
            raise ForbiddenError("System roles cannot be deleted.", code="SYSTEM_ROLE_IMMUTABLE")
        await self.session.delete(role)
        await self.session.commit()

    async def assign_role_to_member(self, ctx: TenantContext, user_id: UUID, role_id: UUID) -> None:
        membership = await self.session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == ctx.organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == "active",
            )
        )
        if membership.scalar_one_or_none() is None:
            raise NotFoundError("Member not found in this organization.")

        role = await self.repo.get_org_role(ctx.organization_id, role_id)
        if role is None:
            raise NotFoundError("Role not found in this organization.")

        role_codes = await self.repo.get_role_permission_codes(role.id)
        assert_no_privilege_escalation(ctx.permissions, role_codes, is_superadmin=ctx.is_superadmin)
        await self.repo.assign_role(ctx.organization_id, user_id, role.id)
        await self.session.commit()

    async def revoke_role_from_member(self, ctx: TenantContext, user_id: UUID, role_id: UUID) -> None:
        await self.repo.revoke_role(ctx.organization_id, user_id, role_id)
        await self.session.commit()
