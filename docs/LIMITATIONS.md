# Known Limitations & Unverified Items — Ozones Core API (`v1.0.6`)

This file separates code implemented and locally verified from capabilities that still require a live deployment check.

## 1. Verified in the current sandbox
- Python syntax compilation passed for `app`, `tests`, `migrations`, and `scripts`.
- v1.0.6 unit suite: 96 tests passed. The test process emitted a non-fatal warning because ARQ is not installed in the isolated authoring sandbox; ARQ is listed in `requirements.txt`.
- Alembic revision history is linear through `0009_v106_runtime_roles`.
- `alembic upgrade head --sql` generated SQL for revisions `0001` through `0009` offline (1,428 lines).

## 2. Not verified against live infrastructure
- Live PostgreSQL/Redis pytest results depend on the target environment; do not infer them from unit tests or offline migration SQL.
- PostgreSQL RLS policies (including tenant, `role_permissions`, read-only permissions catalog, audit insert, and platform-superadmin access), the narrow API-key hash lookup policy, `SECURITY DEFINER`, transaction locks, and tenant isolation were not exercised against a live PostgreSQL instance.
- Redis Lua rate limiting, Redis reconnect behavior, ARQ job execution, scheduled outbox recovery, and shutdown behavior were not exercised against live Redis/ARQ.
- Real SMTP delivery and HTTPS webhook delivery to a controlled endpoint were not exercised.
- Docker/Compose, Nginx TLS termination, backup/restore on a VPS, Ruff, and Mypy were unavailable. Psycopg/Redis/ARQ runtime dependencies were not installed in this isolated sandbox, and external package downloads were unavailable.

## 3. Delivery semantics and operational cautions
- Webhook recovery is at-least-once, not exactly-once. A process can crash after the receiver has accepted a request but before the API records success. Receivers should deduplicate with `event_id`.
- ARQ job arguments for new persistent webhook deliveries contain delivery and organization IDs only; the worker loads payload and decrypts the signing secret from the database.
- The API's readiness endpoint checks its Redis client and ARQ pool. It does not by itself prove PostgreSQL availability or successful email/webhook delivery.
- `resend-verification` and `forgot-password` intentionally return generic messages to prevent account enumeration; they do not reveal whether a queue operation was accepted.

## 4. Pre-production acceptance
1. Apply Alembic migrations on PostgreSQL using the application's least-privilege non-owner role.
2. Test cross-tenant RLS isolation and API-key pre-tenant hash lookup.
3. Run API and ARQ worker against Redis; stop/restart components and verify outbox recovery.
4. Verify webhook retry/backoff and receiver idempotency using a controlled HTTPS endpoint.
5. Verify SMTP and email queue failure handling.
6. Exercise Docker deployment, TLS, encrypted backup, and restore on the target VPS.
