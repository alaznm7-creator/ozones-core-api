# Security Checklist (OWASP ASVS & API Security Top 10)

- [x] Passwords hashed with **Argon2id** (`app/security/crypto.py`); never stored in plaintext.
- [x] Refresh tokens, verification tokens, and API keys stored as **SHA-256 hashes** only.
- [x] Refresh token rotation schema includes `family_id` and `replaced_by_token_id` for reuse detection.
- [x] Double-entry ledger uses `NUMERIC(20, 6)` / `Decimal` and explicitly rejects `float`.
- [x] Row-level locking (`SELECT ... FOR UPDATE`) sorts account IDs deterministically to prevent deadlocks.
- [x] Webhook HMAC-SHA256 verification includes timestamp replay tolerance (`verify_webhook_signature`).
- [x] Path traversal blocked on local file operations (`safe_join_path`).
- [x] Secret redaction applied recursively to JSON logs (`redact_secrets`).
- [x] `DEBUG=true` forbidden when `ENVIRONMENT=production` (Pydantic validator).
- [x] OpenAPI `/docs` disabled in production; unhandled errors never leak stack traces.
- [x] Docker container runs as non-root user (`ozones`, UID `10001`).
- [ ] **Pending live verification:** PostgreSQL RLS enforced with non-superuser DB role (`FORCE ROW LEVEL SECURITY`).
- [ ] **Pending live verification:** Automated cross-tenant IDOR/BOLA test suite run on PostgreSQL.
- [ ] **Pending live verification:** Distributed Redis rate limiting load test.
- [ ] **Pending live verification:** `pip-audit` dependency scan in CI/CD and external penetration test.
