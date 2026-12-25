"""FastAPI routers for Organizations, Teams, Memberships, and Invitations."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_permission
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.auth.schemas import MessageResponse
from app.modules.organizations.schemas import (
    InvitationCreateRequest,
    InvitationOut,
    InvitationTokenRequest,
    MemberOut,
    OrganizationCreateRequest,
    OrganizationOut,
    OrganizationUpdateRequest,
    OwnershipTransferRequest,
    TeamCreateRequest,
    TeamMemberAddRequest,
    TeamOut,
    TeamUpdateRequest,
)
from app.modules.organizations.service import OrganizationService
from app.modules.users.models import User

router = APIRouter(tags=["Organizations & Teams"])


@router.post("/organizations", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
async def create_organization(
    payload: OrganizationCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationOut:
    org = await OrganizationService(session).create_organization(user, payload)
    return OrganizationOut.model_validate(org)


@router.get("/organizations", response_model=list[OrganizationOut])
async def list_my_organizations(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[OrganizationOut]:
    orgs = await OrganizationService(session).list_user_organizations(user.id)
    return [OrganizationOut.model_validate(o) for o in orgs]


@router.get("/organizations/current", response_model=OrganizationOut)
async def get_current_organization(
    ctx: TenantContext = Depends(require_permission("org:read")),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationOut:
    org = await OrganizationService(session).get_current_org(ctx)
    return OrganizationOut.model_validate(org)


@router.patch("/organizations/current", response_model=OrganizationOut)
async def update_current_organization(
    payload: OrganizationUpdateRequest,
    ctx: TenantContext = Depends(require_permission("org:update")),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationOut:
    org = await OrganizationService(session).update_org(ctx, payload)
    return OrganizationOut.model_validate(org)


@router.delete("/organizations/current", response_model=MessageResponse)
async def delete_current_organization(
    ctx: TenantContext = Depends(require_permission("org:delete")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await OrganizationService(session).delete_org(ctx)
    return MessageResponse(message="Organization deleted.")


@router.get("/organizations/current/members", response_model=list[MemberOut])
async def list_members(
    ctx: TenantContext = Depends(require_permission("members:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[MemberOut]:
    return await OrganizationService(session).list_members(ctx)


@router.delete("/organizations/current/members/{user_id}", response_model=MessageResponse)
async def remove_member(
    user_id: UUID,
    ctx: TenantContext = Depends(require_permission("members:remove")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await OrganizationService(session).remove_member(ctx, user_id)
    return MessageResponse(message="Member removed.")


@router.post("/organizations/current/transfer-ownership", response_model=OrganizationOut)
async def transfer_ownership(
    payload: OwnershipTransferRequest,
    ctx: TenantContext = Depends(require_permission("org:transfer_ownership")),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationOut:
    org = await OrganizationService(session).transfer_ownership(ctx, payload.new_owner_user_id)
    return OrganizationOut.model_validate(org)


@router.get("/organizations/current/teams", response_model=list[TeamOut])
async def list_teams(
    ctx: TenantContext = Depends(require_permission("teams:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[TeamOut]:
    teams = await OrganizationService(session).list_teams(ctx)
    return [TeamOut.model_validate(t) for t in teams]


@router.post("/organizations/current/teams", response_model=TeamOut, status_code=status.HTTP_201_CREATED)
async def create_team(
    payload: TeamCreateRequest,
    ctx: TenantContext = Depends(require_permission("teams:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> TeamOut:
    team = await OrganizationService(session).create_team(ctx, payload)
    return TeamOut.model_validate(team)


@router.patch("/organizations/current/teams/{team_id}", response_model=TeamOut)
async def update_team(
    team_id: UUID,
    payload: TeamUpdateRequest,
    ctx: TenantContext = Depends(require_permission("teams:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> TeamOut:
    team = await OrganizationService(session).update_team(ctx, team_id, payload)
    return TeamOut.model_validate(team)


@router.delete("/organizations/current/teams/{team_id}", response_model=MessageResponse)
async def delete_team(
    team_id: UUID,
    ctx: TenantContext = Depends(require_permission("teams:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await OrganizationService(session).delete_team(ctx, team_id)
    return MessageResponse(message="Team deleted.")


@router.post("/organizations/current/teams/{team_id}/members", response_model=MessageResponse)
async def add_team_member(
    team_id: UUID,
    payload: TeamMemberAddRequest,
    ctx: TenantContext = Depends(require_permission("teams:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await OrganizationService(session).add_team_member(ctx, team_id, payload.user_id)
    return MessageResponse(message="Member added to team.")


@router.delete("/organizations/current/teams/{team_id}/members/{user_id}", response_model=MessageResponse)
async def remove_team_member(
    team_id: UUID,
    user_id: UUID,
    ctx: TenantContext = Depends(require_permission("teams:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await OrganizationService(session).remove_team_member(ctx, team_id, user_id)
    return MessageResponse(message="Member removed from team.")


@router.get("/organizations/current/invitations", response_model=list[InvitationOut])
async def list_invitations(
    ctx: TenantContext = Depends(require_permission("members:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[InvitationOut]:
    invs = await OrganizationService(session).list_invitations(ctx)
    return [InvitationOut.model_validate(i) for i in invs]


@router.post(
    "/organizations/current/invitations",
    response_model=InvitationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_invitation(
    payload: InvitationCreateRequest,
    ctx: TenantContext = Depends(require_permission("members:invite")),
    session: AsyncSession = Depends(get_db_session),
) -> InvitationOut:
    inv, _raw_token = await OrganizationService(session).create_invitation(ctx, payload)
    # In production, enqueue _raw_token via ARQ email task; never expose token in response.
    return InvitationOut.model_validate(inv)


@router.post("/invitations/accept", response_model=InvitationOut)
async def accept_invitation(
    payload: InvitationTokenRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> InvitationOut:
    inv = await OrganizationService(session).accept_invitation(user, payload.token)
    return InvitationOut.model_validate(inv)


@router.post("/invitations/decline", response_model=MessageResponse)
async def decline_invitation(
    payload: InvitationTokenRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await OrganizationService(session).decline_invitation(user, payload.token)
    return MessageResponse(message="Invitation declined.")
