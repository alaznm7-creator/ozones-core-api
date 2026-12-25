"""Payment provider factory rejecting unknown providers and unsafe mock usage in production."""

from app.config.settings import get_settings
from app.core.exceptions import BadRequestError
from app.integrations.payments.base import MockPaymentProvider, PaymentProvider


def get_payment_provider(name: str | None = None) -> PaymentProvider:
    settings = get_settings()
    provider_name = (name or settings.PAYMENT_DEFAULT_PROVIDER).lower()
    if provider_name == "mock":
        if settings.ENVIRONMENT == "production":
            raise BadRequestError(
                "MockPaymentProvider is forbidden in production. Configure a verified real provider.",
                code="UNSAFE_PAYMENT_PROVIDER",
            )
        return MockPaymentProvider()
    raise BadRequestError(
        f"Payment provider '{provider_name}' is not configured or implemented.",
        code="PAYMENT_PROVIDER_UNAVAILABLE",
    )
