"""Pure double-entry accounting rules (zero DB dependencies; fully unit-testable)."""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.core.exceptions import InsufficientFundsError, UnbalancedLedgerError

MONEY_QUANT = Decimal("0.000001")


def normalize_amount(value: Decimal | str | int) -> Decimal:
    """Convert to Decimal with 6 fractional digits; rejects floats to avoid binary rounding bugs."""
    if isinstance(value, float):
        raise TypeError("Floating-point values are forbidden for monetary amounts; use Decimal or str.")
    d = Decimal(str(value))
    if d < Decimal("0"):
        raise ValueError("Monetary line amount must be non-negative.")
    return d.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def compute_idempotency_fingerprint(payload: dict) -> str:
    """Deterministic SHA-256 fingerprint to reject idempotency key reuse with a different payload."""
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LedgerLineSpec:
    account_id: str
    direction: str  # "debit" | "credit"
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if isinstance(self.amount, float):
            raise TypeError("Floating-point values are forbidden for monetary amounts.")
        if self.direction not in ("debit", "credit"):
            raise ValueError(f"Invalid ledger direction: {self.direction}")
        if Decimal(str(self.amount)) <= Decimal("0"):
            raise ValueError("Ledger line amount must be strictly positive.")
        if len(self.currency) != 3:
            raise ValueError("Currency must be a 3-letter ISO-4217 code.")


def validate_balanced_entry(lines: list[LedgerLineSpec]) -> dict[str, Decimal]:
    """Ensure every currency has at least 2 lines and SUM(debit) == SUM(credit)."""
    if len(lines) < 2:
        raise UnbalancedLedgerError("A journal entry must contain at least two lines.")

    debits: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    credits: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))

    for line in lines:
        amt = normalize_amount(line.amount)
        if line.direction == "debit":
            debits[line.currency] += amt
        else:
            credits[line.currency] += amt

    all_currencies = set(debits.keys()) | set(credits.keys())
    for cur in all_currencies:
        if debits[cur] != credits[cur]:
            raise UnbalancedLedgerError(
                f"Unbalanced journal entry for {cur}: debit={debits[cur]} != credit={credits[cur]}"
            )
    return {cur: debits[cur] for cur in all_currencies}


def build_reversal_lines(original_lines: list[LedgerLineSpec]) -> list[LedgerLineSpec]:
    """Generate exact reversing lines by swapping debit <-> credit for each original line."""
    reversed_lines: list[LedgerLineSpec] = []
    for line in original_lines:
        flipped = "credit" if line.direction == "debit" else "debit"
        reversed_lines.append(
            LedgerLineSpec(
                account_id=line.account_id,
                direction=flipped,
                amount=normalize_amount(line.amount),
                currency=line.currency,
            )
        )
    validate_balanced_entry(reversed_lines)
    return reversed_lines


def compute_next_balance(
    current_balance: Decimal,
    normal_side: str,
    direction: str,
    amount: Decimal,
    allow_negative: bool = False,
) -> Decimal:
    """Compute updated account balance based on normal side (asset/expense=debit, liability/equity/revenue=credit)."""
    if isinstance(current_balance, float) or isinstance(amount, float):
        raise TypeError("Floating-point values are forbidden for monetary amounts.")
    amt = normalize_amount(amount)
    delta = amt if direction == normal_side else -amt
    next_bal = (Decimal(str(current_balance)) + delta).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    if not allow_negative and next_bal < Decimal("0"):
        raise InsufficientFundsError(f"Resulting balance {next_bal} cannot be negative.")
    return next_bal
