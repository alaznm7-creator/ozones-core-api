"""Phase 4 pure-Python financial, concurrency, billing, and migration tests (executed in sandbox)."""

import ast
import threading
import unittest
from decimal import Decimal
from pathlib import Path

from app.core.exceptions import ConflictError, InsufficientFundsError, UnbalancedLedgerError
from app.modules.billing.rules import assert_subscription_transition, calculate_invoice_totals
from app.modules.ledger.accounting import (
    LedgerLineSpec,
    build_reversal_lines,
    compute_idempotency_fingerprint,
    compute_next_balance,
    validate_balanced_entry,
)
from app.security.crypto import sign_webhook_payload, verify_webhook_signature


class TestPhase4FinancialCore(unittest.TestCase):
    def test_balanced_and_unbalanced_entries(self) -> None:
        totals = validate_balanced_entry(
            [
                LedgerLineSpec("acct-cash", "debit", Decimal("250.00"), "USD"),
                LedgerLineSpec("acct-rev", "credit", Decimal("250.00"), "USD"),
            ]
        )
        self.assertEqual(totals["USD"], Decimal("250.000000"))

        with self.assertRaises(UnbalancedLedgerError):
            validate_balanced_entry(
                [
                    LedgerLineSpec("acct-cash", "debit", Decimal("250.00"), "USD"),
                    LedgerLineSpec("acct-rev", "credit", Decimal("249.99"), "USD"),
                ]
            )

    def test_reversal_entry_zeros_out_balance(self) -> None:
        original = [
            LedgerLineSpec("acct-wallet", "credit", Decimal("75.50"), "USD"),
            LedgerLineSpec("acct-clearing", "debit", Decimal("75.50"), "USD"),
        ]
        rev = build_reversal_lines(original)
        bal = Decimal("0.000000")
        for line in original + rev:
            if line.account_id == "acct-wallet":
                bal = compute_next_balance(bal, "credit", line.direction, line.amount, allow_negative=True)
        self.assertEqual(bal, Decimal("0.000000"))

    def test_float_forbidden_in_ledger_line(self) -> None:
        with self.assertRaises(TypeError):
            LedgerLineSpec("acct-1", "debit", 19.99, "USD")  # type: ignore[arg-type]

    def test_idempotency_fingerprint_detects_tampering(self) -> None:
        p1 = {"amount": "50.00", "currency": "USD", "account": "a"}
        p2 = {"currency": "USD", "account": "a", "amount": "50.00"}  # same payload, different key order
        p3 = {"amount": "50.01", "currency": "USD", "account": "a"}  # altered payload
        self.assertEqual(compute_idempotency_fingerprint(p1), compute_idempotency_fingerprint(p2))
        self.assertNotEqual(compute_idempotency_fingerprint(p1), compute_idempotency_fingerprint(p3))

    def test_concurrent_debit_locking_prevents_double_spend(self) -> None:
        """Simulate 5 concurrent threads trying to debit 60.00 from a 100.00 balance under a row lock."""
        lock = threading.Lock()
        balance = Decimal("100.000000")
        successes = 0
        rejections = 0

        def attempt_debit() -> None:
            nonlocal balance, successes, rejections
            with lock:
                try:
                    balance = compute_next_balance(
                        current_balance=balance,
                        normal_side="credit",
                        direction="debit",
                        amount=Decimal("60.00"),
                        allow_negative=False,
                    )
                    successes += 1
                except InsufficientFundsError:
                    rejections += 1

        threads = [threading.Thread(target=attempt_debit) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(successes, 1)
        self.assertEqual(rejections, 4)
        self.assertEqual(balance, Decimal("40.000000"))

    def test_invoice_decimal_totals(self) -> None:
        totals = calculate_invoice_totals(subtotal="100.00", discount="10.00", tax_rate_percent="15")
        self.assertEqual(totals["subtotal_amount"], Decimal("100.000000"))
        self.assertEqual(totals["discount_amount"], Decimal("10.000000"))
        self.assertEqual(totals["tax_amount"], Decimal("13.500000"))
        self.assertEqual(totals["total_amount"], Decimal("103.500000"))

        with self.assertRaises(ValueError):
            calculate_invoice_totals(subtotal="50.00", discount="60.00")

    def test_subscription_cannot_activate_without_payment(self) -> None:
        with self.assertRaises(ConflictError):
            assert_subscription_transition("pending_payment", "active", payment_confirmed=False)
        # Allowed once verified payment arrives:
        assert_subscription_transition("pending_payment", "active", payment_confirmed=True)
        # Disallowed transition from expired:
        with self.assertRaises(ConflictError):
            assert_subscription_transition("expired", "active", payment_confirmed=True)

    def test_payment_webhook_replay_rejected(self) -> None:
        body = b'{"event_id":"evt_1","event_type":"payment.succeeded","provider_reference":"ref_1"}'
        sig, _ = sign_webhook_payload("whsec_test", body, timestamp=1_700_000_000)
        self.assertTrue(verify_webhook_signature("whsec_test", body, sig, tolerance_seconds=300, now=1_700_000_060))
        self.assertFalse(verify_webhook_signature("whsec_test", body, sig, tolerance_seconds=300, now=1_700_000_600))

    def test_migration_0002_has_numeric_rls_and_immutability_trigger(self) -> None:
        path = Path("migrations/versions/0002_phase4_commercial_financial.py")
        self.assertTrue(path.exists())
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn_names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        self.assertIn("upgrade", fn_names)
        self.assertIn("downgrade", fn_names)
        self.assertIn("Numeric(20, 6)", source)
        self.assertIn("forbid_ledger_mutation", source)
        self.assertIn("ENABLE ROW LEVEL SECURITY", source)


if __name__ == "__main__":
    unittest.main()
