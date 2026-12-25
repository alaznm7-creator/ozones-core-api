"""Pure commercial billing math and subscription state-machine rules."""

from decimal import ROUND_HALF_UP, Decimal

from app.core.exceptions import BadRequestError, ConflictError
from app.modules.ledger.accounting import MONEY_QUANT, normalize_amount

VALID_SUBSCRIPTION_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending_payment": frozenset({"active", "canceled", "expired"}),
    "trialing": frozenset({"active", "past_due", "canceled", "expired"}),
    "active": frozenset({"past_due", "canceled", "expired"}),
    "past_due": frozenset({"active", "canceled", "expired"}),
    "canceled": frozenset({"expired"}),
    "expired": frozenset(),
}


def calculate_invoice_totals(
    subtotal: Decimal | str | int,
    discount: Decimal | str | int = "0",
    tax_rate_percent: Decimal | str | int = "0",
) -> dict[str, Decimal]:
    """Compute invoice subtotal, discount, tax, and total strictly with Decimal."""
    if isinstance(tax_rate_percent, float):
        raise TypeError("Tax rate must be Decimal, int, or str; float is forbidden.")
    sub = normalize_amount(subtotal)
    disc = normalize_amount(discount)
    rate = Decimal(str(tax_rate_percent))
    if sub < Decimal("0"):
        raise ValueError("Subtotal amount cannot be negative.")
    if disc < Decimal("0"):
        raise ValueError("Discount amount cannot be negative.")
    if rate < Decimal("0") or rate > Decimal("100"):
        raise ValueError("Tax rate percent must be between 0 and 100.")
    if disc > sub:
        raise ValueError("Discount amount cannot exceed subtotal.")
    taxable = sub - disc
    tax = (taxable * rate / Decimal("100")).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    total = (taxable + tax).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    if total < Decimal("0"):
        raise ValueError("Invoice total amount cannot be negative.")
    return {
        "subtotal_amount": sub,
        "discount_amount": disc,
        "tax_amount": tax,
        "total_amount": total,
    }


def resolve_server_coupon_discount(
    subtotal: Decimal,
    coupon_code: str | None,
    server_coupons: dict[str, Decimal] | None = None,
) -> Decimal:
    """Resolve coupon discount strictly server-side from configured catalog (KI-008)."""
    if not coupon_code:
        return Decimal("0")
    normalized_code = coupon_code.strip().upper()
    catalog = server_coupons or {}
    if normalized_code not in catalog:
        raise BadRequestError(
            "Invalid or expired coupon code.",
            code="INVALID_COUPON",
        )
    percent = Decimal(str(catalog[normalized_code]))
    if percent < Decimal("0") or percent > Decimal("100"):
        raise BadRequestError("Coupon configuration is invalid.", code="INVALID_COUPON_CONFIG")
    discount = (subtotal * percent / Decimal("100")).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    return min(discount, subtotal)


def assert_subscription_transition(
    current_status: str,
    target_status: str,
    payment_confirmed: bool = False,
) -> None:
    """Enforce valid state transitions and block activating paid subscriptions without confirmed payment."""
    allowed = VALID_SUBSCRIPTION_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        raise ConflictError(
            f"Invalid subscription transition from '{current_status}' to '{target_status}'.",
            code="INVALID_SUBSCRIPTION_TRANSITION",
        )
    if current_status == "pending_payment" and target_status == "active" and not payment_confirmed:
        raise ConflictError(
            "Cannot activate a paid subscription before payment is confirmed.",
            code="PAYMENT_CONFIRMATION_REQUIRED",
        )
