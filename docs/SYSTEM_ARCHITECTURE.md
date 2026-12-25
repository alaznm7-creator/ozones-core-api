# System Architecture — Ozones Core API

**Architecture Style:** Modular Monolith (Async REST API)  
**API Versioning:** `/api/v1`

## 1. High-Level Diagram

```text
Clients (Web / Mobile / Admin / External Services)
                    |
                    v
            Nginx Reverse Proxy (TLS, Security Headers, Body Limits)
                    |
                    v
        FastAPI Application (ASGI / Uvicorn)
  +----------------------------------------------------------+
  | Middleware: RequestID -> Logging -> SecurityHeaders      |
  |             -> CORS -> ErrorHandler                      |
  +----------------------------------------------------------+
  | API Layer: /api/v1/* (Routers + Pydantic Schemas)        |
  |   Dependencies: DB Session, Auth, TenantContext, RBAC,   |
  |                 RateLimit, Idempotency                   |
  +----------------------------------------------------------+
  | Domain Modules (Business Logic / Services / Repos)       |
  |   Identity:   auth, users, organizations, rbac           |
  |   Commercial: subscriptions, billing, ledger             |
  |   Platform:   files, notifications, api_keys,            |
  |               rate_limiting, webhooks                    |
  |   Operations: audit, admin, analytics                    |
  +----------------------------------------------------------+
  | Integrations Layer (Adapter / Provider Interfaces)       |
  |   payments/  |  storage/  |  email/                      |
  +----------------------------------------------------------+
           |                     |                    |
           v                     v                    v
      PostgreSQL               Redis          Object Storage
   (Primary + RLS)       (RateLimit / Queue)   (Local / S3)
                                 |
                                 v
                     ARQ Background Worker
              (Emails, Webhooks, Invoices, Jobs)
```

## 2. Layering Rules (Dependency Direction)

1. `app/api/v1/` -> imports routers from `app/modules/*/router.py` only.
2. `app/modules/*/router.py` -> calls `service.py` and validates with `schemas.py`. Never runs raw SQL directly.
3. `app/modules/*/service.py` -> orchestrates business rules, transactions, audit events, and calls repositories/integrations.
4. `app/modules/*/repository.py` -> encapsulates SQLAlchemy 2.x queries scoped by `organization_id` (tenant) where applicable.
5. `app/modules/*/models.py` -> defines ORM models inheriting from `app/database/base.py`.
6. `app/integrations/` -> abstract interfaces + concrete adapters (`Mock`, `SMTP`, `Local`, `S3`). Core domain modules depend only on interfaces.
7. **No Circular Dependencies:** Cross-module calls happen strictly in the service layer or via well-defined shared utilities in `app/core/` and `app/security/`.

## 3. Core Cross-Cutting Flows

### Request Lifecycle
1. Client sends request with `Authorization: Bearer <jwt>` or `X-API-Key: <key>` and optional `X-Organization-Id` / `Idempotency-Key`.
2. `RequestIDMiddleware` attaches `X-Request-Id` and binds it to structured JSON logs.
3. Auth dependency verifies token signature/expiry (or API key hash + scopes) and checks revocation state.
4. Tenant resolution dependency verifies active membership in PostgreSQL for the requested organization (never trusting client header without membership lookup) and sets `SET LOCAL app.current_tenant_id = '<uuid>'` for RLS defense-in-depth.
5. RBAC dependency checks effective permissions for the user's organization/system role.
6. Redis rate limiter enforces limits by IP, user, API key, or tenant.
7. Business logic executes inside a single SQLAlchemy async transaction.

### Financial Mutation Flow
1. Request provides `Idempotency-Key` header.
2. Service checks `idempotency_keys` table scoped by `(tenant_id, key)`. If completed, returns saved response snapshot.
3. Service locks relevant `ledger_accounts` rows using `SELECT ... FOR UPDATE` ordered deterministically by account ID (prevents deadlocks).
4. Creates balanced `journal_entries` + `ledger_lines` (total debit == total credit, strictly `Decimal`).
5. Commits transaction atomically. Updates idempotency snapshot. Enqueues webhook/notification asynchronously after commit.

## 4. Future Extraction Path
Because every domain lives in `app/modules/<name>/` with explicit schemas and service interfaces, high-throughput domains (`webhooks`, `notifications`, `analytics`, `files`) can later be extracted into standalone services without rewriting the core domain.
