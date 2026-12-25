"""Pydantic schemas for Double-Entry Ledger endpoints (strict Decimal; zero floats)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LedgerAccountCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    account_type: Literal["asset", "liability", "equity", "revenue", "expense"]
    normal_side: Literal["debit", "credit"]
    currency: str = Field(default="USD", min_length=3, max_length=3)
    allow_negative: bool = False


class LedgerAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    code: str
    name: str
    account_type: str
    normal_side: str
    currency: str
    cached_balance: Decimal
    allow_negative: bool
    created_at: datetime


class LedgerLineInput(BaseModel):
    account_id: UUID
    direction: Literal["debit", "credit"]
    amount: Decimal = Field(gt=Decimal("0"))
    currency: str = Field(min_length=3, max_length=3)

    @field_validator("amount", mode="before")
    @classmethod
    def forbid_float(cls, value):
        if isinstance(value, float):
            raise ValueError("Monetary amounts must be passed as string or Decimal, never float.")
        return value


class JournalEntryCreateRequest(BaseModel):
    reference_type: Literal["invoice", "payment", "refund", "transfer", "adjustment"]
    reference_id: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=2, max_length=500)
    lines: list[LedgerLineInput] = Field(min_length=2)
    metadata_json: dict = Field(default_factory=dict)


class ReversalEntryRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class LedgerLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID
    direction: str
    amount: Decimal
    currency: str


class JournalEntryOut(BaseModel):
    id: UUID
    organization_id: UUID
    idempotency_key: str
    reference_type: str
    reference_id: str
    description: str
    reverses_entry_id: UUID | None
    created_by_user_id: UUID | None
    created_at: datetime
    lines: list[LedgerLineOut]


class ReconciliationReport(BaseModel):
    account_id: UUID
    account_code: str
    currency: str
    cached_balance: Decimal
    computed_balance: Decimal
    difference: Decimal
    is_balanced: bool
