"""Structured exception hierarchy and uniform API error responses."""

from typing import Any


class AppError(Exception):
    def __init__(
        self,
        message: str,
        code: str = "INTERNAL_ERROR",
        status_code: int = 500,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


class BadRequestError(AppError):
    def __init__(self, message: str, code: str = "BAD_REQUEST", details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code=code, status_code=400, details=details)


class AuthenticationError(AppError):
    def __init__(self, message: str = "Authentication required.", code: str = "UNAUTHORIZED") -> None:
        super().__init__(message, code=code, status_code=401)


class ForbiddenError(AppError):
    def __init__(self, message: str = "Insufficient permissions.", code: str = "FORBIDDEN") -> None:
        super().__init__(message, code=code, status_code=403)


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found.", code: str = "NOT_FOUND") -> None:
        super().__init__(message, code=code, status_code=404)


class ConflictError(AppError):
    def __init__(self, message: str, code: str = "CONFLICT", details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code=code, status_code=409, details=details)


class RateLimitError(AppError):
    def __init__(self, message: str = "Rate limit exceeded.", retry_after: int = 60) -> None:
        super().__init__(
            message,
            code="RATE_LIMIT_EXCEEDED",
            status_code=429,
            details={"retry_after": retry_after},
        )


class UnbalancedLedgerError(AppError):
    def __init__(self, message: str = "Journal entry debits and credits must balance.") -> None:
        super().__init__(message, code="LEDGER_UNBALANCED", status_code=422)


class InsufficientFundsError(AppError):
    def __init__(self, message: str = "Insufficient account balance.") -> None:
        super().__init__(message, code="INSUFFICIENT_FUNDS", status_code=422)
