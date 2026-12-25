"""Service layer for Organizations, Teams, Memberships, and Invitations."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.tenant import TenantContext
from app.database.session import apply_tenant_rls_context
from app.modules.organizations.models import (
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    Team,
    TeamMember,
)
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import (
    InvitationCreateRequest,
    MemberOut,
    OrganizationCreateRequest,
    OrganizationUpdateRequest,
    TeamCreateRequest,
    TeamUpdateRequest,
)
from app.modules.rbac.constants import DEFAULT_PERMISSIONS, DEFAULT_ROLE_PERMISSIONS
from app.modules.rbac.models import Permission, Role, RolePermission, UserRole
from app.modules.rbac.repository import RBACRepository
from app.modules.users.models import User
from app.security.crypto import generate_opaque_token, hash_token


class OrganizationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = OrganizationRepository(session)
        self.rbac_repo = RBACRepository(session)

    async def _ensure_default_permissions(self) -> dict[str, Permission]:
        existing = await self.rbac_repo.list_permissions(scope=None)
        by_code = {p.code: p for p in existing}
        for code, desc, scope in DEFAULT_PERMISSIONS:
            if code not in by_code:
                perm = Permission(code=code, description=desc, scope=scope)
                self.session.add(perm)
                await self.session.flush()
                by_code[code] = perm
        return by_code

    async def create_organization(self, owner: User, payload: OrganizationCreateRequest) -> Organization:
        slug = payload.slug.lower()
        if await self.repo.get_by_slug(slug) is not None:
            raise ConflictError("Organization slug already taken.", code="SLUG_EXISTS")

        org = Organization(
            name=payload.name.strip(),
            slug=slug,
            owner_user_id=owner.id,
            default_currency=payload.default_currency.upper(),
            status="active",
        )
        self.session.add(org)
        await self.session.flush()
        await apply_tenant_rls_context(self.session, org.id)

        self.session.add(
            OrganizationMembership(
                organization_id=org.id,
                user_id=owner.id,
                status="active",
            )
        )

        perms_by_code = await self._ensure_default_permissions()
        owner_role: Role | None = None
        for role_name, perm_codes in DEFAULT_ROLE_PERMISSIONS.items():
            role = Role(
                organization_id=org.id,
                name=role_name,
                description=f"Default {role_name} role",
                is_system=True,
            )
            self.session.add(role)
            await self.session.flush()
            for code in perm_codes:
                if code in perms_by_code:
                    self.session.add(
                        RolePermission(role_id=role.id, permission_id=perms_by_code[code].id)
                    )
            if role_name == "owner":
                owner_role = role

        if owner_role is not None:
            self.session.add(
                UserRole(organization_id=org.id, user_id=owner.id, role_id=owner_role.id)
            )

        await self.session.commit()
        await self.session.refresh(org)
        return org

    async def list_user_organizations(self, user_id: UUID) -> list[Organization]:
        return await self.repo.list_for_user(user_id)

    async def get_current_org(self, ctx: TenantContext) -> Organization:
        org = await self.repo.get_by_id(ctx.organization_id)
        if org is None:
            raise NotFoundError("Organization not found.")
        return org

    async def update_org(self, ctx: TenantContext, payload: OrganizationUpdateRequest) -> Organization:
        org = await self.get_current_org(ctx)
        if payload.name is not None:
            org.name = payload.name.strip()
        if payload.default_currency is not None:
            org.default_currency = payload.default_currency.upper()
        await self.session.commit()
        await self.session.refresh(org)
        return org

    async def delete_org(self, ctx: TenantContext) -> None:
        org = await self.get_current_org(ctx)
        if org.owner_user_id != ctx.user_id and not ctx.is_superadmin:
            raise ForbiddenError("Only the organization owner can delete this organization.")
        org.deleted_at = datetime.now(timezone.utc)
        org.status = "suspended"
        await self.session.commit()

    async def list_members(self, ctx: TenantContext) -> list[MemberOut]:
        rows = await self.repo.list_members(ctx.organization_id)
        result: list[MemberOut] = []
        for membership, user in rows:
            role_ids = await self.repo.list_member_role_ids(ctx.organization_id, user.id)
            result.append(
                MemberOut(
                    user_id=user.id,
                    email=user.email,
                    full_name=user.full_name,
                    status=membership.status,
                    role_ids=role_ids,
                )
            )
        return result

    async def remove_member(self, ctx: TenantContext, target_user_id: UUID) -> None:
        org = await self.get_current_org(ctx)
        if target_user_id == org.owner_user_id:
            raise BadRequestError("Cannot remove the organization owner. Transfer ownership first.")
        membership = await self.repo.get_membership(ctx.organization_id, target_user_id)
        if membership is None or membership.status != "active":
            raise NotFoundError("Member not found in this organization.")
        membership.status = "removed"
        await self.session.commit()

    async def transfer_ownership(self, ctx: TenantContext, new_owner_user_id: UUID) -> Organization:
        org = await self.get_current_org(ctx)
        if org.owner_user_id != ctx.user_id and not ctx.is_superadmin:
            raise ForbiddenError("Only the current owner can transfer ownership.")
        target_membership = await self.repo.get_membership(ctx.organization_id, new_owner_user_id)
        if target_membership is None or target_membership.status != "active":
            raise BadRequestError("New owner must be an active member of the organization.")
        org.owner_user_id = new_owner_user_id
        owner_role = await self.rbac_repo.get_role_by_name(ctx.organization_id, "owner")
        if owner_role is not None:
            await self.rbac_repo.assign_role(ctx.organization_id, new_owner_user_id, owner_role.id)
        await self.session.commit()
        await self.session.refresh(org)
        return org

    # Teams
    async def list_teams(self, ctx: TenantContext) -> list[Team]:
        return await self.repo.list_teams(ctx.organization_id)

    async def create_team(self, ctx: TenantContext, payload: TeamCreateRequest) -> Team:
        team = Team(
            organization_id=ctx.organization_id,
            name=payload.name.strip(),
            description=payload.description,
        )
        self.session.add(team)
        await self.session.commit()
        await self.session.refresh(team)
        return team

    async def update_team(self, ctx: TenantContext, team_id: UUID, payload: TeamUpdateRequest) -> Team:
        team = await self.repo.get_team(ctx.organization_id, team_id)
        if team is None:
            raise NotFoundError("Team not found.")
        if payload.name is not None:
            team.name = payload.name.strip()
        if payload.description is not None:
            team.description = payload.description
        await self.session.commit()
        await self.session.refresh(team)
        return team

    async def delete_team(self, ctx: TenantContext, team_id: UUID) -> None:
        team = await self.repo.get_team(ctx.organization_id, team_id)
        if team is None:
            raise NotFoundError("Team not found.")
        await self.session.delete(team)
        await self.session.commit()

    async def add_team_member(self, ctx: TenantContext, team_id: UUID, user_id: UUID) -> None:
        team = await self.repo.get_team(ctx.organization_id, team_id)
        if team is None:
            raise NotFoundError("Team not found.")
        membership = await self.repo.get_membership(ctx.organization_id, user_id)
        if membership is None or membership.status != "active":
            raise BadRequestError("User must be an active member of this organization.")
        existing = await self.repo.get_team_member(ctx.organization_id, team_id, user_id)
        if existing is None:
            self.session.add(
                TeamMember(organization_id=ctx.organization_id, team_id=team_id, user_id=user_id)
            )
            await self.session.commit()

    async def remove_team_member(self, ctx: TenantContext, team_id: UUID, user_id: UUID) -> None:
        await self.repo.remove_team_member(ctx.organization_id, team_id, user_id)
        await self.session.commit()

    # Invitations
    async def list_invitations(self, ctx: TenantContext) -> list[OrganizationInvitation]:
        return await self.repo.list_invitations(ctx.organization_id)

    async def create_invitation(
        self, ctx: TenantContext, payload: InvitationCreateRequest
    ) -> tuple[OrganizationInvitation, str]:
        raw_token = generate_opaque_token(32)
        if payload.role_id is not None:
            role = await self.rbac_repo.get_org_role(ctx.organization_id, payload.role_id)
            if role is None:
                raise NotFoundError("Specified role does not exist in this organization.")
        invitation = OrganizationInvitation(
            organization_id=ctx.organization_id,
            email=payload.email.lower(),
            invited_by_user_id=ctx.user_id,
            role_id=payload.role_id,
            token_hash=hash_token(raw_token),
            status="pending",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=payload.expires_in_hours),
        )
        self.session.add(invitation)
        await self.session.commit()
        await self.session.refresh(invitation)
        return invitation, raw_token

    async def accept_invitation(self, user: User, raw_token: str) -> OrganizationInvitation:
        now = datetime.now(timezone.utc)
        inv = await self.repo.get_invitation_by_hash(hash_token(raw_token))
        if inv is None or inv.status != "pending" or now >= inv.expires_at:
            raise BadRequestError("Invalid or expired invitation.", code="INVALID_INVITATION")
        if inv.email.lower() != user.email.lower():
            raise ForbiddenError(
                "This invitation was issued to a different email address.",
                code="INVITATION_EMAIL_MISMATCH",
            )
        await apply_tenant_rls_context(self.session, inv.organization_id)
        existing = await self.repo.get_membership(inv.organization_id, user.id)
        if existing is None:
            self.session.add(
                OrganizationMembership(
                    organization_id=inv.organization_id,
                    user_id=user.id,
                    status="active",
                )
            )
        else:
            existing.status = "active"

        if inv.role_id is not None:
            await self.rbac_repo.assign_role(inv.organization_id, user.id, inv.role_id)

        inv.status = "accepted"
        await self.session.commit()
        await self.session.refresh(inv)
        return inv

    async def decline_invitation(self, user: User, raw_token: str) -> None:
        inv = await self.repo.get_invitation_by_hash(hash_token(raw_token))
        if inv is None or inv.status != "pending":
            raise BadRequestError("Invalid or expired invitation.", code="INVALID_INVITATION")
        if inv.email.lower() != user.email.lower():
            raise ForbiddenError(
                "This invitation was issued to a different email address.",
                code="INVITATION_EMAIL_MISMATCH",
            )
        inv.status = "declined"
        await self.session.commit()
