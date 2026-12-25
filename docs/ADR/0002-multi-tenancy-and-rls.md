# ADR-0002: Multi-Tenancy Strategy (Shared DB + Row-Level Security)

## Status
Accepted

## Context
The system hosts multiple organizations (tenants) inside one PostgreSQL database. Preventing cross-tenant data leakage (IDOR/BOLA) is critical.

## Decision
Use **Shared Database, Shared Schema** with a mandatory `organization_id` column on every tenant-scoped table, enforced by **two independent layers**:
1. **Application Layer:** Every tenant-scoped endpoint resolves `TenantContext` strictly from a verified `organization_memberships` lookup. Repositories require `organization_id` on every query.
2. **Database Layer (Defense-in-Depth):** PostgreSQL Row-Level Security (RLS) policies read `current_setting('app.current_tenant_id', true)::uuid`, set per transaction with `SET LOCAL`.

## Consequences
- Positive: Cost-effective for SaaS, easy migrations/backups, protects against accidentally omitted `WHERE organization_id = ...` clauses.
- Negative: Requires disciplined `SET LOCAL` execution inside transactions and a non-superuser runtime DB role (superusers bypass RLS unless `FORCE ROW LEVEL SECURITY` is set and the role is restricted).
