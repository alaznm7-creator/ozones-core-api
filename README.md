# Ozones Core API (`v1.0.6`)

منظومة Backend API مستقلة متعددة المستأجرين (Multi-Tenant) بمعمارية **Modular Monolith** مبنية باستخدام Python 3.11+ وFastAPI وPostgreSQL وRedis وARQ وSQLAlchemy 2.x Async وAlembic وPydantic، مع Docker Compose وNginx وسكربتات النسخ الاحتياطي والاستعادة.

## الوحدات الرئيسية
- **Identity & Tenancy:** Auth (JWT + Refresh Rotation + Sessions)، Users، Organizations، Teams، Invitations، RBAC.
- **Commercial & Financial:** Subscriptions، Billing، Invoices، Payments، Double-Entry Ledger (`Decimal` / `NUMERIC(20,6)` + Reversals + Idempotency).
- **Platform Services:** Files، Notifications، API Keys، Redis Rate Limiting، Webhooks (SSRF Guard + MultiFernet + Transactional Outbox + recovery poller)، ARQ Worker.
- **Operations:** Immutable Audit Logs، Tenant-Scoped Analytics، Admin API، Prometheus Metrics، Health Checks، Backup/Restore.

## تشغيل Docker
```bash
cp .env.example .env
# استبدل كل CHANGE_ME بكلمات مرور وأسرار قوية وفريدة.
chmod 600 .env
docker compose up --build -d
```

ينشئ PostgreSQL ثلاثة أدوار منفصلة، ثم يشغل خدمة `migrate` قبل API وWorker. لا تستخدم bootstrap أو migrator credentials في `DATABASE_URL` الخاص بالتطبيق.

## تشغيل اختبارات الوحدة
```bash
PYTHONPATH=. python -m unittest discover -s tests/unit -v
```

لتشغيل اختبارات التكامل/الأمان/E2E على PostgreSQL وRedis حقيقيين، اتبع `docs/TESTING_GUIDE.md`. الاختبارات تستخدم `ozones_app`، وهو دور غير Superuser وغير مالك ولا يملك `BYPASSRLS`.

## الترخيص
المشروع مجاني ومفتوح المصدر تحت **Apache License 2.0**. يسمح بالنسخ والتعديل وإعادة التوزيع والاستخدام التجاري وفق شروط الترخيص، مع الحفاظ على إشعارات الحقوق والترخيص وبيان التعديلات. لا يمنح الترخيص حق استخدام العلامة التجارية Ozones بما يوهم أن fork معدل هو الإصدار الرسمي؛ راجع `TRADEMARKS.md`.

## الوثائق والتقارير
- `FIX_REPORT_v1.0.6.md` | `TEST_REPORT_v1.0.6.md` | `REGRESSION_REPORT_v1.0.6.md`
- `docs/PROJECT_OVERVIEW.md` | `docs/SYSTEM_ARCHITECTURE.md` | `docs/ERD.md`
- `docs/API_REFERENCE.md` | `docs/DATABASE_DESIGN.md` | `docs/SECURITY_DESIGN.md`
- `docs/DEPLOYMENT_GUIDE.md` | `docs/BACKUP_RESTORE_GUIDE.md` | `docs/MAINTENANCE_GUIDE.md`
- `docs/TESTING_GUIDE.md` | `docs/TERMUX_NATIVE_TESTING.md` | `docs/TROUBLESHOOTING.md` | `docs/KNOWN_ISSUES.md`

## حدود الاعتماد
نجاح اختبارات الكود لا يغني عن تشغيل الاختبارات الحية على PostgreSQL وRedis/ARQ، أو اختبار SMTP وHTTPS العام. لا يستخدم MockPaymentProvider في بيئة production.
