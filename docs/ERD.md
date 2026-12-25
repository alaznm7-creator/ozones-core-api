# Entity Relationship Diagram (ERD) — Ozones Core API

```mermaid
erDiagram
    users ||--o{ user_sessions : has
    user_sessions ||--o{ refresh_tokens : issues
    users ||--o{ action_tokens : receives
    users ||--o{ organization_memberships : joins
    organizations ||--o{ organization_memberships : has
    organizations ||--o{ teams : owns
    teams ||--o{ team_members : contains
    organizations ||--o{ organization_invitations : sends
    organizations ||--o{ roles : defines
    roles ||--o{ role_permissions : maps
    permissions ||--o{ role_permissions : granted_in
    organizations ||--o{ user_roles : scopes
    users ||--o{ user_roles : holds
    plans ||--o{ subscriptions : configures
    organizations ||--o{ subscriptions : subscribes
    subscriptions ||--o{ subscription_events : logs
    subscriptions ||--o{ invoices : bills
    invoices ||--o{ invoice_lines : contains
    invoices ||--o{ payments : settled_by
    organizations ||--o{ ledger_accounts : owns
    organizations ||--o{ journal_entries : posts
    journal_entries ||--o{ ledger_lines : contains
    ledger_accounts ||--o{ ledger_lines : affects
    organizations ||--o{ idempotency_keys : tracks
    organizations ||--o{ stored_files : stores
    organizations ||--o{ notifications : scopes
    organizations ||--o{ api_keys : issues
    organizations ||--o{ webhook_endpoints : registers
    webhook_endpoints ||--o{ webhook_deliveries : records
    organizations ||--o{ audit_logs : audits
```
