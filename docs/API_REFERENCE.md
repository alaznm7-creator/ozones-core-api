# Ozones Core API — مرجع واجهة البرمجة (API Reference)

الإصدار: `v1.0.0` | المسار الأساسي: `/api/v1` (باستثناء فحوصات الصحة والقياسات).

## المصادقة والترويسات المشتركة
- `Authorization: Bearer <access_token>` — لجميع النقاط المحمية.
- `X-Organization-Id: <org_uuid>` — لتحديد سياق المؤسسة الحالية (يتم التحقق من العضوية والصلاحيات في الخادم وفرض RLS على مستوى PostgreSQL).
- `Idempotency-Key: <unique_key>` — للعمليات المالية الحساسة (إنشاء القيود، المدفوعات).

## الصحة والقياسات (`app/api/v1/health.py`)
- `GET /health/live` — فحص حيوية العملية.
- `GET /health/ready` — فحص الجاهزية (قاعدة البيانات وRedis عند التشغيل الحي).
- `GET /metrics` — مقاييس Prometheus (مخفية من OpenAPI schema).

## المصادقة والجلسات (`/api/v1/auth`)
- `POST /register` | `POST /login` | `POST /refresh` | `POST /logout`
- `GET /sessions` | `DELETE /sessions/{session_id}`
- `POST /verify-email` | `POST /resend-verification`
- `POST /forgot-password` | `POST /reset-password` | `POST /change-password`

## المستخدمون (`/api/v1/users`)
- `GET /me` | `PATCH /me` | `POST /me/change-email` | `POST /me/deactivate` | `GET /me/export`

## المؤسسات والفرق والدعوات (`/api/v1`)
- `POST /organizations` | `GET /organizations`
- `GET /organizations/current` | `PATCH /organizations/current` | `DELETE /organizations/current`
- `GET /organizations/current/members` | `DELETE /organizations/current/members/{user_id}`
- `POST /organizations/current/transfer-ownership`
- `GET /organizations/current/teams` | `POST /organizations/current/teams` | `PATCH /organizations/current/teams/{team_id}` | `DELETE /organizations/current/teams/{team_id}`
- `POST /organizations/current/teams/{team_id}/members` | `DELETE /organizations/current/teams/{team_id}/members/{user_id}`
- `GET /organizations/current/invitations` | `POST /organizations/current/invitations`
- `POST /invitations/accept` | `POST /invitations/decline`

## الصلاحيات والأدوار (`/api/v1/rbac`)
- `GET /permissions` | `GET /roles` | `POST /roles` | `PATCH /roles/{role_id}` | `DELETE /roles/{role_id}`
- `POST /members/{user_id}/roles` | `DELETE /members/{user_id}/roles/{role_id}`

## الاشتراكات والفوترة والمدفوعات (`/api/v1/billing`)
- `GET /plans` | `POST /plans`
- `GET /subscriptions` | `POST /subscriptions` | `POST /subscriptions/{subscription_id}/cancel`
- `GET /invoices`
- `POST /payments` | `POST /payments/{payment_id}/refund`
- `POST /webhooks/{provider_name}`

## الدفتر المالي المزدوج (`/api/v1/ledger`)
- `GET /accounts` | `POST /accounts` | `GET /accounts/{account_id}/reconcile`
- `GET /entries` | `POST /entries` | `POST /entries/{entry_id}/reverse`

## الملفات (`/api/v1/files`)
- `GET ""` | `POST /upload` | `GET /{file_id}` | `GET /{file_id}/download` | `GET /{file_id}/signed-url` | `PATCH /{file_id}` | `DELETE /{file_id}`

## الإشعارات (`/api/v1/notifications`)
- `GET ""` | `POST /{notification_id}/read` | `GET /preferences` | `PUT /preferences`

## مفاتيح API (`/api/v1/api-keys`)
- `GET ""` | `POST ""` | `POST /{key_id}/revoke` | `POST /{key_id}/rotate`

## Webhooks (`/api/v1/webhooks`)
- `GET /endpoints` | `POST /endpoints` | `POST /endpoints/{endpoint_id}/rotate-secret` | `DELETE /endpoints/{endpoint_id}` | `GET /deliveries`

## سجل التدقيق والتحليلات (`/api/v1/audit`, `/api/v1/analytics`)
- `GET /audit` — سجل تدقيق للقراءة فقط مع حجب الأسرار (`redact_secrets`).
- `GET /analytics/organization` — إحصاءات المؤسسة الحالية فقط مع عزل المستأجرين واستخدام `Decimal`.

## الإدارة العليا (`/api/v1/admin` — تتطلب `Superadmin`)
- `GET /overview` | `GET /users` | `POST /users/{user_id}/suspend`
- `GET /organizations` | `POST /organizations/{org_id}/suspend`
- `GET /subscriptions` | `GET /invoices` | `GET /payments` | `GET /audit-logs`
