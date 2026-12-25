"""Platform Superadmin Management router (strictly separated from organization admin permissions)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_superadmin
from app.core.exceptions import NotFoundError
from app.database.session import get_db_session
from app.modules.audit.router import AuditLogOut, AuditService
from app.modules.auth.schemas import MessageResponse
from app.modules.billing.models import Invoice, Payment, Subscription
from app.modules.billing.schemas import InvoiceOut, PaymentOut, SubscriptionOut
from app.modules.organizations.models import Organization
from app.modules.organizations.schemas import OrganizationOut
from app.modules.platform.models import AuditLog
from app.modules.users.models import User
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/admin", tags=["Platform Admin"])


@router.get("/overview")
async def platform_overview(
    _: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, int]:
    users_count = (await session.execute(select(func.count(User.id)))).scalar_one()
    orgs_count = (await session.execute(select(func.count(Organization.id)))).scalar_one()
    subs_count = (await session.execute(select(func.count(Subscription.id)))).scalar_one()
    payments_count = (await session.execute(select(func.count(Payment.id)))).scalar_one()
    return {
        "total_users": int(users_count),
        "total_organizations": int(orgs_count),
        "total_subscriptions": int(subs_count),
        "total_payments": int(payments_count),
    }


@router.get("/users", response_model=list[UserOut])
async def admin_list_users(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> list[UserOut]:
    res = await session.execute(select(User).order_by(User.created_at.desc()).limit(limit))
    return [UserOut.model_validate(u) for u in res.scalars().all()]


@router.post("/users/{user_id}/suspend", response_model=MessageResponse)
async def admin_suspend_user(
    user_id: UUID,
    actor: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    res = await session.execute(select(User).where(User.id == user_id))
    target = res.scalar_one_or_none()
    if target is None:
        raise NotFoundError("User not found.")
    target.status = "suspended"
    await AuditService(session).record(
        action="admin.user.suspended",
        resource_type="user",
        resource_id=str(user_id),
        actor_user_id=actor.id,
    )
    await session.commit()
    return MessageResponse(message="User suspended.")


@router.get("/organizations", response_model=list[OrganizationOut])
async def admin_list_organizations(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> list[OrganizationOut]:
    res = await session.execute(
        select(Organization).order_by(Organization.created_at.desc()).limit(limit)
    )
    return [OrganizationOut.model_validate(o) for o in res.scalars().all()]


@router.post("/organizations/{org_id}/suspend", response_model=MessageResponse)
async def admin_suspend_organization(
    org_id: UUID,
    actor: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    res = await session.execute(select(Organization).where(Organization.id == org_id))
    org = res.scalar_one_or_none()
    if org is None:
        raise NotFoundError("Organization not found.")
    org.status = "suspended"
    await AuditService(session).record(
        action="admin.organization.suspended",
        resource_type="organization",
        resource_id=str(org_id),
        organization_id=org_id,
        actor_user_id=actor.id,
    )
    await session.commit()
    return MessageResponse(message="Organization suspended.")


@router.get("/subscriptions", response_model=list[SubscriptionOut])
async def admin_list_subscriptions(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> list[SubscriptionOut]:
    res = await session.execute(select(Subscription).order_by(Subscription.created_at.desc()).limit(limit))
    return [SubscriptionOut.model_validate(s) for s in res.scalars().all()]


@router.get("/invoices", response_model=list[InvoiceOut])
async def admin_list_invoices(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> list[InvoiceOut]:
    res = await session.execute(select(Invoice).order_by(Invoice.created_at.desc()).limit(limit))
    return [InvoiceOut.model_validate(i) for i in res.scalars().all()]


@router.get("/payments", response_model=list[PaymentOut])
async def admin_list_payments(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> list[PaymentOut]:
    res = await session.execute(select(Payment).order_by(Payment.created_at.desc()).limit(limit))
    return [PaymentOut.model_validate(p) for p in res.scalars().all()]


@router.get("/audit-logs", response_model=list[AuditLogOut])
async def admin_list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    _: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> list[AuditLogOut]:
    res = await session.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit))
    return [AuditLogOut.model_validate(a) for a in res.scalars().all()]
