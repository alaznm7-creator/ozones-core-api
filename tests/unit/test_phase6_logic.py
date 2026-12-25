"""Phase 6 unit tests: real Fernet/MultiFernet encryption & rotation (KI-009), migration 0004, and audit rules."""

import ast
import unittest
from pathlib import Path

from cryptography.fernet import Fernet

from app.core.exceptions import AuthenticationError
from app.security.secrets_crypto import (
    decrypt_secret,
    encrypt_secret,
    rotate_secret_ciphertext,
)


class TestKI009WebhookSecretEncryption(unittest.TestCase):
    def test_encrypt_decrypt_roundtrip_and_no_plaintext_leak(self) -> None:
        key = Fernet.generate_key().decode("utf-8")
        plaintext = "whsec_super_secret_value_12345"
        ct = encrypt_secret(plaintext, key)
        self.assertNotIn(plaintext, ct)
        self.assertEqual(decrypt_secret(ct, key), plaintext)

    def test_wrong_key_rejected(self) -> None:
        key1 = Fernet.generate_key().decode("utf-8")
        key2 = Fernet.generate_key().decode("utf-8")
        ct = encrypt_secret("whsec_abc", key1)
        with self.assertRaises(AuthenticationError):
            decrypt_secret(ct, key2)

    def test_zero_downtime_key_rotation(self) -> None:
        old_key = Fernet.generate_key().decode("utf-8")
        new_key = Fernet.generate_key().decode("utf-8")
        plaintext = "whsec_rotate_me_safely"

        # 1. Encrypt with old key
        old_ct = encrypt_secret(plaintext, old_key)

        # 2. During rotation window: newest key first, old key second
        combined = f"{new_key},{old_key}"
        self.assertEqual(decrypt_secret(old_ct, combined), plaintext)

        # 3. Re-encrypt ciphertext to newest key without losing plaintext
        new_ct = rotate_secret_ciphertext(old_ct, combined)
        self.assertNotEqual(old_ct, new_ct)

        # 4. After dropping old key, new_key alone decrypts cleanly
        self.assertEqual(decrypt_secret(new_ct, new_key), plaintext)
        with self.assertRaises(AuthenticationError):
            decrypt_secret(new_ct, old_key)


class TestPhase6Migrations(unittest.TestCase):
    def test_migration_0004_has_audit_immutability_and_rls(self) -> None:
        path = Path("migrations/versions/0004_phase6_audit_immutability.py")
        self.assertTrue(path.exists())
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn_names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        self.assertIn("upgrade", fn_names)
        self.assertIn("downgrade", fn_names)
        self.assertIn("0003_phase5_platform", source)
        self.assertIn("forbid_audit_mutation", source)
        self.assertIn("ENABLE ROW LEVEL SECURITY", source)


if __name__ == "__main__":
    unittest.main()
