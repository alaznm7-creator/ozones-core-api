"""Repository layer for Organizations, Teams, Memberships, and Invitations."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.organizations.models import (
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
    TeamMember,
)
from app.modules.rbac.models import UserRole
from app.modules.users.models import User


class OrganizationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, organization_id: UUID) -> Organization | None:
        res = await self.session.execute(
            select(Organization).where(
                Organization.id == organization_id, Organization.deleted_at.is_(None)
            )
        )
        return res.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Organization | None:
        res = await self.session.execute(
            select(Organization).where(Organization.slug == slug.lower())
        )
        return res.scalar_one_or_none()

    async def list_for_user(self, user_id: UUID) -> list[Organization]:
        res = await self.session.execute(
            select(Organization)
            .join(OrganizationMembership, OrganizationMembership.organization_id == Organization.id)
            .where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == "active",
                Organization.deleted_at.is_(None),
            )
            .order_by(Organization.name)
        )
        return list(res.scalars().all())

    async def get_membership(self, organization_id: UUID, user_id: UUID) -> OrganizationMembership | None:
        res = await self.session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
            )
        )
        return res.scalar_one_or_none()

    async def list_members(self, organization_id: UUID) -> list[tuple[OrganizationMembership, User]]:
        res = await self.session.execute(
            select(OrganizationMembership, User)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.status == "active",
            )
            .order_by(User.full_name)
        )
        return list(res.all())

    async def list_member_role_ids(self, organization_id: UUID, user_id: UUID) -> list[UUID]:
        res = await self.session.execute(
            select(UserRole.role_id).where(
                UserRole.organization_id == organization_id,
                UserRole.user_id == user_id,
            )
        )
        return list(res.scalars().all())

    async def list_teams(self, organization_id: UUID) -> list[Team]:
        res = await self.session.execute(
            select(Team).where(Team.organization_id == organization_id).order_by(Team.name)
        )
        return list(res.scalars().all())

    async def get_team(self, organization_id: UUID, team_id: UUID) -> Team | None:
        res = await self.session.execute(
            select(Team).where(Team.organization_id == organization_id, Team.id == team_id)
        )
        return res.scalar_one_or_none()

    async def get_team_member(self, organization_id: UUID, team_id: UUID, user_id: UUID) -> TeamMember | None:
        res = await self.session.execute(
            select(TeamMember).where(
                TeamMember.organization_id == organization_id,
                TeamMember.team_id == team_id,
                TeamMember.user_id == user_id,
            )
        )
        return res.scalar_one_or_none()

    async def remove_team_member(self, organization_id: UUID, team_id: UUID, user_id: UUID) -> None:
        await self.session.execute(
            delete(TeamMember).where(
                TeamMember.organization_id == organization_id,
                TeamMember.team_id == team_id,
                TeamMember.user_id == user_id,
            )
        )

    async def list_invitations(self, organization_id: UUID) -> list[OrganizationInvitation]:
        res = await self.session.execute(
            select(OrganizationInvitation)
            .where(OrganizationInvitation.organization_id == organization_id)
            .order_by(OrganizationInvitation.created_at.desc())
        )
        return list(res.scalars().all())

    async def get_invitation_by_hash(self, token_hash: str) -> OrganizationInvitation | None:
        res = await self.session.execute(
            select(OrganizationInvitation)
            .where(OrganizationInvitation.token_hash == token_hash)
            .with_for_update()
        )
        return res.scalar_one_or_none()
