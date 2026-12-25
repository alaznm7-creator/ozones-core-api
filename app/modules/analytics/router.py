"""Tenant-isolated Analytics router reporting exact DB aggregates (Decimal for money)."""

from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.billing.models import Invoice, Subscription
from app.modules.files.models import StoredFile
from app.modules.organizations.models import OrganizationMembership, Team
from app.modules.platform.models import APIKey, WebhookEndpoint


class OrganizationAnalyticsOut(BaseModel):
    organization_id: str
    active_members: int
    teams: int
    active_subscriptions: int
    paid_invoices_count: int
    paid_invoices_total: Decimal
    stored_files_count: int
    stored_files_bytes: int
    active_api_keys: int
    active_webhook_endpoints: int


router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/organization", response_model=OrganizationAnalyticsOut)
async def organization_analytics(
    ctx: TenantContext = Depends(require_permission("org:read")),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationAnalyticsOut:
    org_id = ctx.organization_id

    members = (
        await session.execute(
            select(func.count(OrganizationMembership.id)).where(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.status == "active",
            )
        )
    ).scalar_one()

    teams = (
        await session.execute(select(func.count(Team.id)).where(Team.organization_id == org_id))
    ).scalar_one()

    active_subs = (
        await session.execute(
            select(func.count(Subscription.id)).where(
                Subscription.organization_id == org_id,
                Subscription.status == "active",
            )
        )
    ).scalar_one()

    inv_row = (
        await session.execute(
            select(func.count(Invoice.id), func.coalesce(func.sum(Invoice.total_amount), 0)).where(
                Invoice.organization_id == org_id,
                Invoice.status == "paid",
            )
        )
    ).one()

    file_row = (
        await session.execute(
            select(func.count(StoredFile.id), func.coalesce(func.sum(StoredFile.size_bytes), 0)).where(
                StoredFile.organization_id == org_id,
                StoredFile.is_deleted.is_(False),
            )
        )
    ).one()

    api_keys = (
        await session.execute(
            select(func.count(APIKey.id)).where(
                APIKey.organization_id == org_id,
                APIKey.revoked_at.is_(None),
            )
        )
    ).scalar_one()

    webhooks = (
        await session.execute(
            select(func.count(WebhookEndpoint.id)).where(
                WebhookEndpoint.organization_id == org_id,
                WebhookEndpoint.is_active.is_(True),
            )
        )
    ).scalar_one()

    return OrganizationAnalyticsOut(
        organization_id=str(org_id),
        active_members=int(members),
        teams=int(teams),
        active_subscriptions=int(active_subs),
        paid_invoices_count=int(inv_row[0]),
        paid_invoices_total=Decimal(str(inv_row[1])),
        stored_files_count=int(file_row[0]),
        stored_files_bytes=int(file_row[1]),
        active_api_keys=int(api_keys),
        active_webhook_endpoints=int(webhooks),
    )
