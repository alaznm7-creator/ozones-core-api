# Ozones Core API — نظرة عامة على المشروع (Project Overview)

**Ozones Core API** منظومة Backend API مستقلة متعددة المستأجرين (Multi-Tenant) مبنية بنمط **Modular Monolith** باستخدام Python وFastAPI وPostgreSQL وRedis وARQ، مصممة كأساس تجاري قابل لإعادة الاستخدام والتخصيص والنشر على VPS Linux.

## الوحدات المنجزة (`v1.0.0`)
- **Identity & Tenancy:** Auth (JWT + Refresh Rotation + Sessions)، Users، Organizations، Teams، Invitations، RBAC.
- **Commercial & Financial:** Subscriptions، Billing/Invoices/Payments، Double-Entry Ledger (`Decimal`/`NUMERIC(20,6)` + Reversals + Idempotency)، Payment Provider Adapter.
- **Platform Services:** File Management (مع تخزين مجرد وروابط موقعة)، Notifications، API Keys، Rate Limiting، Webhooks (مع SSRF protection وتشفير `MultiFernet` وتدوير الأسرار)، ARQ Worker.
- **Operations & Governance:** Immutable Audit Logs (مع `redact_secrets`)، Tenant-Scoped Analytics، Superadmin-only Admin API، Prometheus Metrics، Health Checks، Encrypted Backup/Restore Scripts.

## خارج النطاق (Out of Scope)
- لا توجد واجهات Frontend أو تطبيقات جوال.
- لا توجد نماذج ذكاء اصطناعي مدمجة.
- لا توجد معمارية Microservices (النظام Modular Monolith مقصوداً لتقليل التعقيد التشغيلي).
