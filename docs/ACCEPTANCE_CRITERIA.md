# Acceptance Criteria & Commercial Readiness Sign-Off (`v1.0.0`)

| # | Criterion | Status | Evidence / Notes |
| :--- | :--- | :--- | :--- |
| 1 | Local runnable structure & Docker Compose | IMPLEMENTED | `Dockerfile`, `docker-compose.yml`, `.env.example` (live Docker build pending buyer host) |
| 2 | PostgreSQL + Redis connectivity | IMPLEMENTED / PENDING LIVE | Configured in `settings.py` & Compose; live test pending |
| 3 | Linear Alembic Migrations (`0001`–`0004`) | TESTED (AST) / PENDING LIVE | Chain verified linearly; run `alembic upgrade head` on live PG |
| 4 | Auth, Sessions, Refresh Rotation, Lockout | IMPLEMENTED / TESTED (Unit) | Rules unit-tested; HTTP flow requires PG |
| 5 | Multi-tenancy & PostgreSQL RLS | IMPLEMENTED / PENDING LIVE | Strict membership lookup + `SET LOCAL` + RLS policies (`0001`–`0004`) |
| 6 | RBAC & Anti-Privilege-Escalation | IMPLEMENTED / TESTED (Unit) | `assert_no_privilege_escalation` tested locally |
| 7 | Double-Entry Ledger (`Decimal`, Reversals, Locks) | IMPLEMENTED / TESTED (Unit) | Balance, float ban, reversal, idempotency, 5-thread lock sim passed |
| 8 | Subscriptions, Billing & Webhook Verification | IMPLEMENTED / TESTED (Unit) | Server-side pricing, activation guard, replay rejection passed |
| 9 | Encrypted Webhook Secrets & Rotation (`KI-009`) | TESTED (Local) | Real `MultiFernet` roundtrip, rotation & wrong-key rejection passed |
| 10 | File Management, Notifications, API Keys, SSRF Guard | IMPLEMENTED / TESTED (Unit) | Validation, sanitization, SSRF guard & MockEmail passed |
| 11 | Read-only Immutable Audit Logs | IMPLEMENTED / PENDING LIVE | Read-only router + redaction + PG trigger (`0004`) |
| 12 | Admin Separation (`require_superadmin`) & Analytics | IMPLEMENTED / PENDING LIVE | Completely separated from org admins |
| 13 | Encrypted Backup & Restore | TESTED (Files) / PENDING LIVE (PG) | File backup/restore drill passed byte-for-byte; PG drill pending live DB |
| 14 | Zero hardcoded real secrets / clean IP handoff | VERIFIED (Audit) | `.env.example` uses placeholders; `LICENSE` & deps documented |
| 15 | Known issues & limitations transparently documented | VERIFIED | `docs/KNOWN_ISSUES.md`, `docs/LIMITATIONS.md`, `docs/TEST_REPORT.md` |

**Commercial Sign-Off Recommendation:** Do **not** deploy directly to live paying traffic until the buyer/CI runner executes `alembic upgrade head` + `pytest` against live PostgreSQL (non-superuser role) & Redis, wires a real payment/SMTP provider, and performs an external security review.
