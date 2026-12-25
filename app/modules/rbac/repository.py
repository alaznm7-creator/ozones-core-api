"""Repository layer for RBAC queries."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.rbac.models import Permission, Role, RolePermission, UserRole


class RBACRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_permissions(self, scope: str | None = None) -> list[Permission]:
        stmt = select(Permission).order_by(Permission.code)
        if scope:
            stmt = stmt.where(Permission.scope == scope)
        res = await self.session.execute(stmt)
        return list(res.scalars().all())

    async def get_permissions_by_codes(self, codes: list[str]) -> list[Permission]:
        if not codes:
            return []
        res = await self.session.execute(select(Permission).where(Permission.code.in_(codes)))
        return list(res.scalars().all())

    async def list_org_roles(self, organization_id: UUID) -> list[Role]:
        res = await self.session.execute(
            select(Role)
            .where(Role.organization_id == organization_id)
            .order_by(Role.name)
        )
        return list(res.scalars().all())

    async def get_org_role(self, organization_id: UUID, role_id: UUID) -> Role | None:
        res = await self.session.execute(
            select(Role).where(Role.organization_id == organization_id, Role.id == role_id)
        )
        return res.scalar_one_or_none()

    async def get_role_by_name(self, organization_id: UUID, name: str) -> Role | None:
        res = await self.session.execute(
            select(Role).where(Role.organization_id == organization_id, Role.name == name)
        )
        return res.scalar_one_or_none()

    async def get_role_permission_codes(self, role_id: UUID) -> list[str]:
        res = await self.session.execute(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == role_id)
            .order_by(Permission.code)
        )
        return list(res.scalars().all())

    async def replace_role_permissions(self, role_id: UUID, permission_ids: list[UUID]) -> None:
        await self.session.execute(delete(RolePermission).where(RolePermission.role_id == role_id))
        for pid in permission_ids:
            self.session.add(RolePermission(role_id=role_id, permission_id=pid))
        await self.session.flush()

    async def assign_role(self, organization_id: UUID, user_id: UUID, role_id: UUID) -> None:
        existing = await self.session.execute(
            select(UserRole).where(
                UserRole.organization_id == organization_id,
                UserRole.user_id == user_id,
                UserRole.role_id == role_id,
            )
        )
        if existing.scalar_one_or_none() is None:
            self.session.add(
                UserRole(organization_id=organization_id, user_id=user_id, role_id=role_id)
            )
            await self.session.flush()

    async def revoke_role(self, organization_id: UUID, user_id: UUID, role_id: UUID) -> None:
        await self.session.execute(
            delete(UserRole).where(
                UserRole.organization_id == organization_id,
                UserRole.user_id == user_id,
                UserRole.role_id == role_id,
            )
        )
