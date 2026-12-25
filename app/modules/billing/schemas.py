"""Pydantic schemas for Plans, Subscriptions, Invoices, Payments, and Webhooks."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PlanCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    price_amount: Decimal = Field(ge=Decimal("0"))
    billing_interval: Literal["monthly", "yearly"]
    trial_days: int = Field(default=0, ge=0, le=365)
    limits_json: dict = Field(default_factory=dict)
    features_json: dict = Field(default_factory=dict)

    @field_validator("price_amount", mode="before")
    @classmethod
    def forbid_float(cls, value):
        if isinstance(value, float):
            raise ValueError("price_amount must be string or Decimal, never float.")
        return value


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    description: str | None
    currency: str
    price_amount: Decimal
    billing_interval: str
    trial_days: int
    is_active: bool
    limits_json: dict
    features_json: dict


class SubscribeRequest(BaseModel):
    """Public subscription request (KI-008): forbids client-controlled discounts or tax rates."""

    model_config = ConfigDict(extra="forbid")

    plan_id: UUID
    coupon_code: str | None = Field(default=None, min_length=2, max_length=64)


class AdminSubscribeOverrideRequest(BaseModel):
    """Privileged Superadmin-only subscription override allowing explicit discount/tax."""

    model_config = ConfigDict(extra="forbid")

    organization_id: UUID
    plan_id: UUID
    discount_amount: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    tax_rate_percent: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("100"))
    reason: str = Field(min_length=3, max_length=255)

    @field_validator("discount_amount", "tax_rate_percent", mode="before")
    @classmethod
    def forbid_float(cls, value):
        if isinstance(value, float):
            raise ValueError("Financial fields must be string or Decimal, never float.")
        return value


class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    plan_id: UUID
    status: str
    current_period_start: datetime
    current_period_end: datetime
    cancel_at_period_end: bool
    canceled_at: datetime | None


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    subscription_id: UUID | None
    invoice_number: str
    currency: str
    subtotal_amount: Decimal
    discount_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    status: str
    due_at: datetime | None
    paid_at: datetime | None


class PaymentCreateRequest(BaseModel):
    invoice_id: UUID
    provider: str | None = None


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    invoice_id: UUID | None
    provider: str
    provider_reference: str
    currency: str
    amount: Decimal
    status: str
    refunded_amount: Decimal


class RefundRequest(BaseModel):
    amount: Decimal = Field(gt=Decimal("0"))
    reason: str = Field(min_length=3, max_length=255)

    @field_validator("amount", mode="before")
    @classmethod
    def forbid_float(cls, value):
        if isinstance(value, float):
            raise ValueError("amount must be string or Decimal, never float.")
        return value
