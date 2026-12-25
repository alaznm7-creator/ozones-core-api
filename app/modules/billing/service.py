"""Billing & Subscriptions service enforcing server-side pricing, atomic ledger posting, and webhook deduplication."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AuthenticationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.tenant import TenantContext
from app.database.session import apply_tenant_rls_context
from app.integrations.payments.registry import get_payment_provider
from app.modules.billing.models import (
    Invoice,
    InvoiceLine,
    Payment,
    PaymentWebhookEvent,
    Plan,
    Subscription,
    SubscriptionEvent,
)
from app.modules.billing.repository import BillingRepository
from app.modules.billing.rules import (
    assert_subscription_transition,
    calculate_invoice_totals,
    resolve_server_coupon_discount,
)
from app.modules.billing.schemas import (
    AdminSubscribeOverrideRequest,
    PaymentCreateRequest,
    PlanCreateRequest,
    RefundRequest,
    SubscribeRequest,
)
from app.modules.ledger.accounting import LedgerLineSpec
from app.modules.ledger.repository import LedgerRepository
from app.modules.ledger.service import LedgerService
from app.modules.webhooks.dispatcher import (
    dispatch_pending_outbox_records,
    persist_webhook_outbox_records,
)

# Server-controlled tax rate default (can be wired to Settings/tax provider).
DEFAULT_SERVER_TAX_RATE_PERCENT = Decimal("0")
# Server-controlled coupon catalog (percent off). Replace with DB-backed coupon table when launching campaigns.
SERVER_COUPON_CATALOG: dict[str, Decimal] = {}


class BillingService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = BillingRepository(session)

    async def create_plan(self, payload: PlanCreateRequest) -> Plan:
        if await self.repo.get_plan_by_code(payload.code.strip()) is not None:
            raise ConflictError("Plan code already exists.", code="PLAN_EXISTS")
        plan = Plan(
            code=payload.code.strip(),
            name=payload.name.strip(),
            description=payload.description,
            currency=payload.currency.upper(),
            price_amount=payload.price_amount,
            billing_interval=payload.billing_interval,
            trial_days=payload.trial_days,
            limits_json=payload.limits_json,
            features_json=payload.features_json,
        )
        self.session.add(plan)
        await self.session.commit()
        await self.session.refresh(plan)
        return plan

    async def _create_subscription_and_invoice(
        self,
        organization_id: UUID,
        actor_user_id: UUID,
        plan: Plan,
        discount_amount: Decimal,
        tax_rate_percent: Decimal,
        reason: str,
    ) -> tuple[Subscription, Invoice]:
        now = datetime.now(timezone.utc)
        period_days = 365 if plan.billing_interval == "yearly" else 30
        if plan.trial_days > 0:
            initial_status = "trialing"
            period_end = now + timedelta(days=plan.trial_days)
        elif plan.price_amount == Decimal("0"):
            initial_status = "active"
            period_end = now + timedelta(days=period_days)
        else:
            # Paid subscription stays pending_payment until verified payment succeeds.
            initial_status = "pending_payment"
            period_end = now + timedelta(days=period_days)

        sub = Subscription(
            organization_id=organization_id,
            plan_id=plan.id,
            status=initial_status,
            current_period_start=now,
            current_period_end=period_end,
        )
        self.session.add(sub)
        await self.session.flush()

        self.session.add(
            SubscriptionEvent(
                organization_id=organization_id,
                subscription_id=sub.id,
                previous_status=None,
                new_status=initial_status,
                reason=reason,
                actor_user_id=actor_user_id,
            )
        )

        totals = calculate_invoice_totals(
            subtotal=plan.price_amount,
            discount=discount_amount,
            tax_rate_percent=tax_rate_percent,
        )
        invoice_number = f"INV-{now.strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"
        inv_status = "paid" if totals["total_amount"] == Decimal("0") else "open"
        invoice = Invoice(
            organization_id=organization_id,
            subscription_id=sub.id,
            invoice_number=invoice_number,
            currency=plan.currency,
            subtotal_amount=totals["subtotal_amount"],
            discount_amount=totals["discount_amount"],
            tax_amount=totals["tax_amount"],
            total_amount=totals["total_amount"],
            status=inv_status,
            due_at=now + timedelta(days=7),
            paid_at=now if inv_status == "paid" else None,
        )
        self.session.add(invoice)
        await self.session.flush()

        self.session.add(
            InvoiceLine(
                organization_id=organization_id,
                invoice_id=invoice.id,
                description=f"{plan.name} ({plan.billing_interval})",
                quantity=1,
                unit_amount=plan.price_amount,
                line_total=plan.price_amount,
            )
        )

        await self.session.commit()
        await self.session.refresh(sub)
        await self.session.refresh(invoice)
        return sub, invoice

    async def subscribe(
        self, ctx: TenantContext, payload: SubscribeRequest
    ) -> tuple[Subscription, Invoice]:
        """Create subscription + invoice using strictly server-side pricing, coupon, and tax rules (KI-008)."""
        plan = await self.repo.get_plan(payload.plan_id)
        if plan is None or not plan.is_active:
            raise NotFoundError("Plan not found or inactive.")

        discount_amount = resolve_server_coupon_discount(
            subtotal=Decimal(str(plan.price_amount)),
            coupon_code=payload.coupon_code,
            server_coupons=SERVER_COUPON_CATALOG,
        )
        return await self._create_subscription_and_invoice(
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            plan=plan,
            discount_amount=discount_amount,
            tax_rate_percent=DEFAULT_SERVER_TAX_RATE_PERCENT,
            reason="Subscription created",
        )

    async def admin_subscribe_override(
        self,
        admin_user_id: UUID,
        payload: AdminSubscribeOverrideRequest,
    ) -> tuple[Subscription, Invoice]:
        """Superadmin-only subscription creation with explicit discount/tax override (KI-008)."""
        await apply_tenant_rls_context(self.session, payload.organization_id)
        plan = await self.repo.get_plan(payload.plan_id)
        if plan is None or not plan.is_active:
            raise NotFoundError("Plan not found or inactive.")
        if payload.discount_amount > Decimal(str(plan.price_amount)):
            raise BadRequestError(
                "Discount amount cannot exceed plan price.",
                code="INVALID_DISCOUNT",
            )
        return await self._create_subscription_and_invoice(
            organization_id=payload.organization_id,
            actor_user_id=admin_user_id,
            plan=plan,
            discount_amount=payload.discount_amount,
            tax_rate_percent=payload.tax_rate_percent,
            reason=f"Admin override: {payload.reason}",
        )

    async def initiate_payment(
        self, ctx: TenantContext, idempotency_key: str, payload: PaymentCreateRequest
    ) -> Payment:
        """Initiate payment strictly using the server-stored Invoice.total_amount."""
        existing = await self.repo.get_payment_by_idempotency(ctx.organization_id, idempotency_key)
        if existing is not None:
            return existing

        invoice = await self.repo.get_invoice(ctx.organization_id, payload.invoice_id)
        if invoice is None:
            raise NotFoundError("Invoice not found.")
        if invoice.status != "open":
            raise ConflictError(f"Invoice cannot be paid in status '{invoice.status}'.", code="INVOICE_NOT_PAYABLE")

        provider = get_payment_provider(payload.provider)
        intent = await provider.create_payment(
            amount=Decimal(str(invoice.total_amount)),
            currency=invoice.currency,
            idempotency_key=idempotency_key,
            metadata={"invoice_id": str(invoice.id), "organization_id": str(ctx.organization_id)},
        )

        payment = Payment(
            organization_id=ctx.organization_id,
            invoice_id=invoice.id,
            provider=intent.provider,
            provider_reference=intent.provider_reference,
            idempotency_key=idempotency_key,
            currency=invoice.currency,
            amount=Decimal(str(invoice.total_amount)),
            status="pending",  # Activated only by verified confirmation/webhook.
        )
        self.session.add(payment)
        await self.session.commit()
        await self.session.refresh(payment)
        return payment

    async def process_payment_webhook(
        self,
        provider_name: str,
        raw_body: bytes,
        signature_header: str,
        event_id: str,
        event_type: str,
        provider_reference: str,
        require_ledger_accounts: bool = True,
        arq_pool: object | None = None,
    ) -> dict[str, str]:
        """Verify HMAC signature, deduplicate event_id, and atomically confirm payment + ledger entry.

        All state changes (PaymentWebhookEvent, Payment, Invoice, Subscription, SubscriptionEvent,
        and balanced Double-Entry JournalEntry) execute inside ONE DB transaction so a failure
        during ledger posting rolls back cleanly and allows safe webhook retry.
        """
        provider = get_payment_provider(provider_name)
        if not provider.verify_webhook(raw_body, signature_header):
            raise AuthenticationError("Invalid webhook signature.", code="INVALID_WEBHOOK_SIGNATURE")

        if await self.repo.webhook_event_exists(provider_name, event_id):
            return {"status": "duplicate_ignored", "event_id": event_id}

        now = datetime.now(timezone.utc)
        # KI-006: Safely resolve tenant UUID via SECURITY DEFINER function before querying RLS-protected payments.
        tenant_res = await self.session.execute(
            text("SELECT resolve_payment_tenant(:ref)"),
            {"ref": provider_reference},
        )
        resolved_org_id = tenant_res.scalar_one_or_none()
        if resolved_org_id is None:
            raise NotFoundError("Payment reference not found.")
        await apply_tenant_rls_context(self.session, resolved_org_id)

        payment = await self.repo.get_payment_by_ref(provider_reference)
        if payment is None:
            raise NotFoundError("Payment reference not found.")

        try:
            self.session.add(
                PaymentWebhookEvent(
                    provider=provider_name,
                    event_id=event_id,
                    event_type=event_type,
                    payload_json={"provider_reference": provider_reference},
                    processed_at=now,
                )
            )

            if event_type == "payment.succeeded" and payment.status != "succeeded":
                # Guarantee ledger posting happens inside the SAME transaction before committing.
                ledger_repo = LedgerRepository(self.session)
                cash_acct = await ledger_repo.get_account_by_code(
                    payment.organization_id, "CASH", payment.currency
                )
                rev_acct = await ledger_repo.get_account_by_code(
                    payment.organization_id, "REVENUE", payment.currency
                )
                if (cash_acct is None or rev_acct is None) and require_ledger_accounts:
                    raise ConflictError(
                        "Cannot confirm payment without organization CASH and REVENUE ledger accounts.",
                        code="LEDGER_ACCOUNTS_MISSING",
                    )

                payment.status = "succeeded"
                if payment.invoice_id is not None:
                    invoice = await self.repo.get_invoice(payment.organization_id, payment.invoice_id)
                    if invoice is not None and invoice.status == "open":
                        invoice.status = "paid"
                        invoice.paid_at = now
                        if invoice.subscription_id is not None:
                            sub = await self.repo.get_subscription(payment.organization_id, invoice.subscription_id)
                            if sub is not None and sub.status in ("pending_payment", "trialing", "past_due"):
                                prev = sub.status
                                assert_subscription_transition(prev, "active", payment_confirmed=True)
                                sub.status = "active"
                                self.session.add(
                                    SubscriptionEvent(
                                        organization_id=sub.organization_id,
                                        subscription_id=sub.id,
                                        previous_status=prev,
                                        new_status="active",
                                        reason=f"Verified payment {payment.provider_reference}",
                                    )
                                )

                if cash_acct is not None and rev_acct is not None:
                    await LedgerService(self.session).post_journal_entry(
                        organization_id=payment.organization_id,
                        idempotency_key=f"payment:{payment.id}:confirmed",
                        reference_type="payment",
                        reference_id=str(payment.id),
                        description=f"Confirmed payment {payment.provider_reference}",
                        lines=[
                            LedgerLineSpec(str(cash_acct.id), "debit", Decimal(str(payment.amount)), payment.currency),
                            LedgerLineSpec(str(rev_acct.id), "credit", Decimal(str(payment.amount)), payment.currency),
                        ],
                        commit=False,
                    )
            elif event_type == "payment.failed":
                payment.status = "failed"

            # Transactional Outbox: persist WebhookDelivery rows INSIDE the same DB transaction.
            outbox_deliveries, outbox_endpoints = ([], {})
            if event_type in ("payment.succeeded", "payment.failed"):
                outbox_deliveries, outbox_endpoints = await persist_webhook_outbox_records(
                    self.session,
                    organization_id=payment.organization_id,
                    event_id=event_id,
                    event_type=event_type,
                    payload={
                        "payment_id": str(payment.id),
                        "invoice_id": str(payment.invoice_id) if payment.invoice_id else None,
                        "provider_reference": payment.provider_reference,
                        "amount": str(payment.amount),
                        "currency": payment.currency,
                        "status": payment.status,
                    },
                )

            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        # Best-effort handoff to ARQ AFTER commit: queue outage never rolls back confirmed payment.
        if outbox_deliveries:
            await dispatch_pending_outbox_records(
                outbox_deliveries,
                outbox_endpoints,
                arq_pool,
                session=self.session,
            )

        return {"status": "processed", "event_id": event_id}

    async def refund_payment(
        self, ctx: TenantContext, payment_id: UUID, payload: RefundRequest
    ) -> Payment:
        payment = await self.repo.get_payment_for_org(ctx.organization_id, payment_id)
        if payment is None:
            raise NotFoundError("Payment not found.")
        if payment.status != "succeeded":
            raise ConflictError("Only succeeded payments can be refunded.")
        remaining = Decimal(str(payment.amount)) - Decimal(str(payment.refunded_amount))
        if payload.amount > remaining:
            raise BadRequestError(f"Refund exceeds remaining refundable amount ({remaining}).")

        provider = get_payment_provider(payment.provider)
        await provider.refund_payment(payment.provider_reference, payload.amount)
        payment.refunded_amount = Decimal(str(payment.refunded_amount)) + payload.amount
        if payment.refunded_amount == Decimal(str(payment.amount)):
            payment.status = "refunded"
        await self.session.commit()
        await self.session.refresh(payment)
        return payment

    async def cancel_subscription(self, ctx: TenantContext, subscription_id: UUID, arq_pool: object | None = None) -> Subscription:
        sub = await self.repo.get_subscription(ctx.organization_id, subscription_id)
        if sub is None:
            raise NotFoundError("Subscription not found.")
        prev = sub.status
        assert_subscription_transition(prev, "canceled")
        now = datetime.now(timezone.utc)
        sub.status = "canceled"
        sub.canceled_at = now
        self.session.add(
            SubscriptionEvent(
                organization_id=ctx.organization_id,
                subscription_id=sub.id,
                previous_status=prev,
                new_status="canceled",
                reason="Canceled by organization member",
                actor_user_id=ctx.user_id,
            )
        )
        outbox_deliveries, outbox_endpoints = await persist_webhook_outbox_records(
            self.session,
            organization_id=ctx.organization_id,
            event_id=f"sub:{sub.id}:canceled",
            event_type="subscription.canceled",
            payload={
                "subscription_id": str(sub.id),
                "plan_id": str(sub.plan_id),
                "status": sub.status,
                "canceled_at": now.isoformat(),
            },
        )
        await self.session.commit()
        if outbox_deliveries:
            await dispatch_pending_outbox_records(
                outbox_deliveries,
                outbox_endpoints,
                arq_pool,
                session=self.session,
            )
        await self.session.refresh(sub)
        return sub
