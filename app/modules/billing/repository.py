"""Repository layer for Plans, Subscriptions, Invoices, Payments, and Webhook Events."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.billing.models import (
    Invoice,
    Payment,
    PaymentWebhookEvent,
    Plan,
    Subscription,
)


class BillingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_active_plans(self) -> list[Plan]:
        res = await self.session.execute(
            select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_amount)
        )
        return list(res.scalars().all())

    async def get_plan(self, plan_id: UUID) -> Plan | None:
        res = await self.session.execute(select(Plan).where(Plan.id == plan_id))
        return res.scalar_one_or_none()

    async def get_plan_by_code(self, code: str) -> Plan | None:
        res = await self.session.execute(select(Plan).where(Plan.code == code))
        return res.scalar_one_or_none()

    async def list_subscriptions(self, organization_id: UUID) -> list[Subscription]:
        res = await self.session.execute(
            select(Subscription)
            .where(Subscription.organization_id == organization_id)
            .order_by(Subscription.created_at.desc())
        )
        return list(res.scalars().all())

    async def get_subscription(self, organization_id: UUID, subscription_id: UUID) -> Subscription | None:
        res = await self.session.execute(
            select(Subscription)
            .where(
                Subscription.organization_id == organization_id,
                Subscription.id == subscription_id,
            )
            .with_for_update()
        )
        return res.scalar_one_or_none()

    async def list_invoices(self, organization_id: UUID) -> list[Invoice]:
        res = await self.session.execute(
            select(Invoice)
            .where(Invoice.organization_id == organization_id)
            .order_by(Invoice.created_at.desc())
        )
        return list(res.scalars().all())

    async def get_invoice(self, organization_id: UUID, invoice_id: UUID) -> Invoice | None:
        res = await self.session.execute(
            select(Invoice)
            .where(Invoice.organization_id == organization_id, Invoice.id == invoice_id)
            .with_for_update()
        )
        return res.scalar_one_or_none()

    async def get_payment_by_ref(self, provider_reference: str) -> Payment | None:
        res = await self.session.execute(
            select(Payment)
            .where(Payment.provider_reference == provider_reference)
            .with_for_update()
        )
        return res.scalar_one_or_none()

    async def get_payment_by_idempotency(
        self, organization_id: UUID, idempotency_key: str
    ) -> Payment | None:
        res = await self.session.execute(
            select(Payment).where(
                Payment.organization_id == organization_id,
                Payment.idempotency_key == idempotency_key,
            )
        )
        return res.scalar_one_or_none()

    async def get_payment_for_org(self, organization_id: UUID, payment_id: UUID) -> Payment | None:
        res = await self.session.execute(
            select(Payment)
            .where(Payment.organization_id == organization_id, Payment.id == payment_id)
            .with_for_update()
        )
        return res.scalar_one_or_none()

    async def webhook_event_exists(self, provider: str, event_id: str) -> bool:
        res = await self.session.execute(
            select(PaymentWebhookEvent.id).where(
                PaymentWebhookEvent.provider == provider,
                PaymentWebhookEvent.event_id == event_id,
            )
        )
        return res.scalar_one_or_none() is not None
