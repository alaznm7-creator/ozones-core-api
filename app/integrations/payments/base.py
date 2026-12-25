"""Abstract PaymentProvider interface and MockPaymentProvider for local testing."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4


@dataclass(frozen=True)
class PaymentIntentResult:
    provider: str
    provider_reference: str
    status: str  # pending|succeeded|failed
    checkout_url: str | None = None


class PaymentProvider(ABC):
    name: str

    @abstractmethod
    async def create_payment(
        self, amount: Decimal, currency: str, idempotency_key: str, metadata: dict | None = None
    ) -> PaymentIntentResult: ...

    @abstractmethod
    async def get_payment_status(self, provider_reference: str) -> str: ...

    @abstractmethod
    async def refund_payment(self, provider_reference: str, amount: Decimal) -> str: ...

    @abstractmethod
    def verify_webhook(self, payload: bytes, signature_header: str) -> bool: ...


class MockPaymentProvider(PaymentProvider):
    """Non-production mock provider for local development and automated testing."""

    name = "mock"

    def __init__(self, webhook_secret: str = "mock_webhook_secret_dev_only") -> None:
        self._webhook_secret = webhook_secret
        self._payments: dict[str, str] = {}

    async def create_payment(
        self, amount: Decimal, currency: str, idempotency_key: str, metadata: dict | None = None
    ) -> PaymentIntentResult:
        ref = f"mock_pay_{uuid4().hex[:16]}"
        self._payments[ref] = "succeeded"
        return PaymentIntentResult(provider=self.name, provider_reference=ref, status="succeeded")

    async def get_payment_status(self, provider_reference: str) -> str:
        return self._payments.get(provider_reference, "not_found")

    async def refund_payment(self, provider_reference: str, amount: Decimal) -> str:
        if provider_reference not in self._payments:
            return "not_found"
        self._payments[provider_reference] = "refunded"
        return "refunded"

    def verify_webhook(self, payload: bytes, signature_header: str) -> bool:
        from app.security.crypto import verify_webhook_signature

        return verify_webhook_signature(self._webhook_secret, payload, signature_header)
