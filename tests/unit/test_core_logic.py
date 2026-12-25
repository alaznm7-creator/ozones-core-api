"""Pure-Python unittest suite executed directly inside the sandbox (zero external DB/Redis needed)."""

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from app.core.exceptions import InsufficientFundsError, UnbalancedLedgerError
from app.core.logging import redact_secrets
from app.modules.ledger.accounting import (
    LedgerLineSpec,
    compute_next_balance,
    normalize_amount,
    validate_balanced_entry,
)
from app.modules.rbac.policy import has_permission
from app.security.crypto import (
    generate_api_key,
    hash_token,
    safe_join_path,
    sign_webhook_payload,
    verify_webhook_signature,
)


class TestSecurityAndCrypto(unittest.TestCase):
    def test_api_key_generation_and_hashing(self) -> None:
        raw, prefix, digest = generate_api_key("oz_live_")
        self.assertTrue(raw.startswith("oz_live_"))
        self.assertTrue(raw.startswith(prefix))
        self.assertEqual(digest, hash_token(raw))
        self.assertNotIn(raw, digest)
        self.assertEqual(len(digest), 64)

    def test_webhook_hmac_sign_and_verify(self) -> None:
        payload = b'{"event":"invoice.paid","amount":"49.99"}'
        secret = "test_secret_value"
        header, ts = sign_webhook_payload(secret, payload, timestamp=1_700_000_000)
        self.assertTrue(
            verify_webhook_signature(secret, payload, header, tolerance_seconds=300, now=1_700_000_120)
        )
        # Wrong secret rejected
        self.assertFalse(
            verify_webhook_signature("wrong_secret", payload, header, tolerance_seconds=300, now=1_700_000_120)
        )
        # Expired timestamp (replay attack) rejected
        self.assertFalse(
            verify_webhook_signature(secret, payload, header, tolerance_seconds=300, now=1_700_000_500)
        )

    def test_path_traversal_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            safe = safe_join_path(base, "tenant_a/invoice.pdf")
            self.assertTrue(str(safe).startswith(str(base.resolve())))
            with self.assertRaises(ValueError):
                safe_join_path(base, "../../etc/passwd")
            with self.assertRaises(ValueError):
                safe_join_path(base, "/etc/passwd")


class TestLedgerAccounting(unittest.TestCase):
    def test_forbids_float_amounts(self) -> None:
        with self.assertRaises(TypeError):
            normalize_amount(10.5)  # type: ignore[arg-type]

    def test_balanced_entry_passes(self) -> None:
        totals = validate_balanced_entry(
            [
                LedgerLineSpec("acct-1", "debit", Decimal("100.25"), "USD"),
                LedgerLineSpec("acct-2", "credit", Decimal("100.25"), "USD"),
            ]
        )
        self.assertEqual(totals["USD"], Decimal("100.250000"))

    def test_unbalanced_entry_rejected(self) -> None:
        with self.assertRaises(UnbalancedLedgerError):
            validate_balanced_entry(
                [
                    LedgerLineSpec("acct-1", "debit", Decimal("100.00"), "USD"),
                    LedgerLineSpec("acct-2", "credit", Decimal("99.99"), "USD"),
                ]
            )

    def test_insufficient_funds_rejected(self) -> None:
        with self.assertRaises(InsufficientFundsError):
            compute_next_balance(
                current_balance=Decimal("50.00"),
                normal_side="credit",
                direction="debit",
                amount=Decimal("60.00"),
                allow_negative=False,
            )

    def test_credit_normal_side_math(self) -> None:
        bal = compute_next_balance(
            current_balance=Decimal("50.00"),
            normal_side="credit",
            direction="credit",
            amount=Decimal("25.50"),
        )
        self.assertEqual(bal, Decimal("75.500000"))


class TestRBACAndLogging(unittest.TestCase):
    def test_rbac_matching(self) -> None:
        self.assertTrue(has_permission(["billing:read"], "billing:read"))
        self.assertTrue(has_permission(["billing:*"], "billing:write"))
        self.assertTrue(has_permission(["*"], "anything:delete"))
        self.assertTrue(has_permission([], "admin:manage", is_superadmin=True))
        self.assertFalse(has_permission(["billing:read"], "billing:write"))
        self.assertFalse(has_permission(["users:read"], "billing:read"))

    def test_secret_redaction(self) -> None:
        raw = {"email": "u@example.com", "password": "secret!", "nested": {"api_key": "oz_live_123"}}
        redacted = redact_secrets(raw)
        self.assertEqual(redacted["password"], "[REDACTED]")
        self.assertEqual(redacted["nested"]["api_key"], "[REDACTED]")
        self.assertEqual(redacted["email"], "u@example.com")
        self.assertEqual(redact_secrets("Bearer abc.def.ghi"), "Bearer [REDACTED]")


if __name__ == "__main__":
    unittest.main()
