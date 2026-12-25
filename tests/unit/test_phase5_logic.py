"""Phase 5 pure-Python unit tests executed directly inside the sandbox."""

import ast
import asyncio
import unittest
from pathlib import Path
from uuid import uuid4

from app.core.exceptions import BadRequestError
from app.integrations.email.base import MockEmailProvider
from app.modules.files.validation import build_storage_key, sanitize_filename, validate_upload
from app.modules.webhooks.ssrf import validate_webhook_url


class TestPhase5PlatformLogic(unittest.TestCase):
    def test_file_validation_and_sanitization(self) -> None:
        self.assertEqual(sanitize_filename("../../evil/report.pdf"), "report.pdf")
        self.assertEqual(validate_upload("application/pdf; charset=utf-8", 1024, 10_000), "application/pdf")
        with self.assertRaises(BadRequestError):
            validate_upload("application/x-msdownload", 1024, 10_000)
        with self.assertRaises(BadRequestError):
            validate_upload("application/pdf", 20_000, 10_000)
        with self.assertRaises(BadRequestError):
            validate_upload("application/pdf", 0, 10_000)
        org_id = uuid4()
        key = build_storage_key(org_id, "../../invoice.PDF")
        self.assertTrue(key.startswith(f"{org_id}/"))
        self.assertTrue(key.endswith(".pdf"))
        self.assertNotIn("..", key)

    def test_webhook_ssrf_guard(self) -> None:
        self.assertEqual(
            validate_webhook_url("https://hooks.customer.example/events", require_https=True),
            "https://hooks.customer.example/events",
        )
        for bad in (
            "http://hooks.customer.example/events",  # non-HTTPS
            "https://localhost/hook",
            "https://127.0.0.1/hook",
            "https://169.254.169.254/latest/meta-data/",
            "https://10.0.0.5/internal",
            "file:///etc/passwd",
        ):
            with self.assertRaises(BadRequestError, msg=f"Should block {bad}"):
                validate_webhook_url(bad, require_https=True)

    def test_mock_email_provider(self) -> None:
        provider = MockEmailProvider()
        res = asyncio.run(provider.send_email("test@example.com", "Hello", "World"))
        self.assertEqual(res.status, "mocked")
        self.assertEqual(len(provider.sent), 1)

    def test_migration_0003_has_rls_and_ki006_function(self) -> None:
        path = Path("migrations/versions/0003_phase5_platform_services.py")
        self.assertTrue(path.exists())
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn_names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        self.assertIn("upgrade", fn_names)
        self.assertIn("downgrade", fn_names)
        self.assertIn("0002_phase4_financial", source)
        self.assertIn("resolve_payment_tenant", source)
        self.assertIn("SECURITY DEFINER", source)
        self.assertIn("ENABLE ROW LEVEL SECURITY", source)


if __name__ == "__main__":
    unittest.main()
