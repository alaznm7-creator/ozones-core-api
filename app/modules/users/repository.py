"""Repository for User Management queries."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.organizations.models import OrganizationMembership
from app.modules.users.models import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_email(self, email: str) -> User | None:
        res = await self.session.execute(
            select(User).where(User.email == email.lower(), User.deleted_at.is_(None))
        )
        return res.scalar_one_or_none()

    async def list_user_organization_ids(self, user_id: UUID) -> list[UUID]:
        res = await self.session.execute(
            select(OrganizationMembership.organization_id).where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == "active",
            )
        )
        return list(res.scalars().all())
