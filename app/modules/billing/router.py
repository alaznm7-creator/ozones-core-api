"""FastAPI router for Plans, Subscriptions, Invoices, Payments, and Payment Webhooks."""

import json
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission, require_superadmin
from app.core.exceptions import BadRequestError
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.billing.repository import BillingRepository
from app.modules.billing.schemas import (
    AdminSubscribeOverrideRequest,
    InvoiceOut,
    PaymentCreateRequest,
    PaymentOut,
    PlanCreateRequest,
    PlanOut,
    RefundRequest,
    SubscribeRequest,
    SubscriptionOut,
)
from app.modules.billing.service import BillingService
from app.modules.users.models import User

router = APIRouter(prefix="/billing", tags=["Subscriptions & Billing"])


@router.get("/plans", response_model=list[PlanOut])
async def list_plans(session: AsyncSession = Depends(get_db_session)) -> list[PlanOut]:
    plans = await BillingRepository(session).list_active_plans()
    return [PlanOut.model_validate(p) for p in plans]


@router.post("/plans", response_model=PlanOut, status_code=status.HTTP_201_CREATED)
async def create_plan(
    payload: PlanCreateRequest,
    _: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> PlanOut:
    plan = await BillingService(session).create_plan(payload)
    return PlanOut.model_validate(plan)


@router.get("/subscriptions", response_model=list[SubscriptionOut])
async def list_subscriptions(
    ctx: TenantContext = Depends(require_permission("billing:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[SubscriptionOut]:
    subs = await BillingRepository(session).list_subscriptions(ctx.organization_id)
    return [SubscriptionOut.model_validate(s) for s in subs]


@router.post("/subscriptions", response_model=dict, status_code=status.HTTP_201_CREATED)
async def subscribe(
    payload: SubscribeRequest,
    ctx: TenantContext = Depends(require_permission("billing:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    sub, inv = await BillingService(session).subscribe(ctx, payload)
    return {
        "subscription": SubscriptionOut.model_validate(sub).model_dump(mode="json"),
        "invoice": InvoiceOut.model_validate(inv).model_dump(mode="json"),
    }


@router.post(
    "/admin/subscriptions/override",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
)
async def admin_subscribe_override(
    payload: AdminSubscribeOverrideRequest,
    admin_user: User = Depends(require_superadmin),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Superadmin-only subscription creation with explicit discount/tax override (KI-008)."""
    sub, inv = await BillingService(session).admin_subscribe_override(admin_user.id, payload)
    return {
        "subscription": SubscriptionOut.model_validate(sub).model_dump(mode="json"),
        "invoice": InvoiceOut.model_validate(inv).model_dump(mode="json"),
    }


@router.post("/subscriptions/{subscription_id}/cancel", response_model=SubscriptionOut)
async def cancel_subscription(
    subscription_id: UUID,
    request: Request,
    ctx: TenantContext = Depends(require_permission("billing:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> SubscriptionOut:
    arq_pool = getattr(request.app.state, "arq_pool", None)
    sub = await BillingService(session).cancel_subscription(ctx, subscription_id, arq_pool=arq_pool)
    return SubscriptionOut.model_validate(sub)


@router.get("/invoices", response_model=list[InvoiceOut])
async def list_invoices(
    ctx: TenantContext = Depends(require_permission("billing:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[InvoiceOut]:
    invoices = await BillingRepository(session).list_invoices(ctx.organization_id)
    return [InvoiceOut.model_validate(i) for i in invoices]


@router.post("/payments", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
async def initiate_payment(
    payload: PaymentCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: TenantContext = Depends(require_permission("billing:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> PaymentOut:
    if not idempotency_key:
        raise BadRequestError("Idempotency-Key header is required.", code="IDEMPOTENCY_KEY_REQUIRED")
    payment = await BillingService(session).initiate_payment(ctx, idempotency_key, payload)
    return PaymentOut.model_validate(payment)


@router.post("/payments/{payment_id}/refund", response_model=PaymentOut)
async def refund_payment(
    payment_id: UUID,
    payload: RefundRequest,
    ctx: TenantContext = Depends(require_permission("billing:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> PaymentOut:
    payment = await BillingService(session).refund_payment(ctx, payment_id, payload)
    return PaymentOut.model_validate(payment)


@router.post("/webhooks/{provider_name}")
async def payment_webhook(
    provider_name: str,
    request: Request,
    signature_header: str = Header(alias="X-Ozones-Signature"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    raw_body = await request.body()
    data = json.loads(raw_body.decode("utf-8"))
    return await BillingService(session).process_payment_webhook(
        provider_name=provider_name,
        raw_body=raw_body,
        signature_header=signature_header,
        event_id=str(data["event_id"]),
        event_type=str(data["event_type"]),
        provider_reference=str(data["provider_reference"]),
        arq_pool=getattr(request.app.state, "arq_pool", None),
    )
