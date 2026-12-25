# Ozones Core API — حالة المشروع (`v1.0.6`)

آخر تحديث: **25 كانون الأول 2026**

## الحالة الحالية

- النسخة البرمجية الحالية: `v1.0.6`.
- المشروع Modular Monolith مستقل متعدد المستأجرين.
- الترخيص: Apache License 2.0؛ مجاني ومفتوح المصدر مع سياسة علامة تجارية مستقلة.
- PostgreSQL هو مصدر البيانات الأساسي؛ Redis للـ rate limiting والمهام الخلفية عبر ARQ.
- قاعدة بيانات التطبيق تستخدم دور `ozones_app` المقيد، والترحيلات تستخدم `ozones_migrator`، ودالة payment resolver تستخدم دور `ozones_webhook_resolver` محدوداً.

## إصلاحات v1.0.6

1. فصل bootstrap/migrator/runtime/resolver roles ومنع تشغيل التطبيق بحساب Superuser أو مالك جدول أو `BYPASSRLS`.
2. نقل ملكية مخطط `public` والكائنات القديمة إلى حساب الترحيلات، دون نقل ملكية قاعدة البيانات.
3. تثبيت `search_path` لدالة `resolve_payment_tenant`، وتقييد مالكها وصلاحيات تنفيذها.
4. إضافة سياسات RLS مفقودة لـ `roles` و`role_permissions` و`email_delivery_logs` و`audit_logs`، وجعل كتالوج `permissions` للقراءة فقط ومنع ربط صلاحيات system بأدوار المؤسسات.
5. إضافة سياسات وصول عابر للمؤسسات لمسارات المنصة الإدارية؛ لا تُفعّل إلا بعد تحقق `require_superadmin` وتبقى transaction-local.
6. استبدال اختبارات `NotImplementedError` باختبارات PostgreSQL فعلية للأدوار وRLS وrollback الدفع والتدقيق.
7. إصلاح fixtures لتستخدم `TEST_DATABASE_URL` و`TEST_REDIS_URL`، وتبدأ lifespan وتفتح جلسة منفصلة لكل طلب.
8. استخدام Psycopg 3 للاتصال المتزامن وغير المتزامن، لتقليل الاعتماديات الأصلية الإضافية على Termux.
9. فصل مهمة Alembic عن تشغيل API/Worker في Docker Compose، وجعل Nginx TLS profile اختيارياً إلى حين تركيب الشهادات.

## نتائج التحقق في بيئة العمل الحالية

- `python -m compileall -q app migrations tests scripts`: ناجح.
- `python -m unittest discover -s tests/unit -v`: **96/96 ناجحة**.
- `alembic upgrade head --sql`: نجح في توليد SQL Offline للهجرات من `0001` حتى `0009` (تم توليد SQL للهجرات 0001–0009؛ 1428 سطراً في المراجعة الحالية).
- `bash -n` لسكريبتات bootstrap وDocker init: ناجح.
- تم إعداد اختبارات pytest الحية، بما فيها RLS للـ role_permissions وسجلات التدقيق ووصول platform-admin؛ لكنها لم تُشغّل على PostgreSQL/Redis فعليين داخل بيئة الفحص هذه.

## ما يلزم قبل الاعتماد الإنتاجي

- تشغيل `scripts/test/run_live_tests.sh` على قاعدة PostgreSQL حقيقية مع الأدوار الثلاثة وRedis/ARQ فعليين.
- نجاح اختبارات RLS، صلاحيات resolver، التدفق المالي، التزامن وOutbox.
- اختبار SMTP حقيقي، endpoint Webhook HTTPS عام مضبوط، Docker Compose وNginx مع شهادة صحيحة.
- اختبار النسخ الاحتياطي والاستعادة على قاعدة staging.

**لا تعتبر نتائج unit/offline بديلاً عن الاختبارات الحية، ولا تعتبر النسخة معتمدة إنتاجياً قبل إغلاق هذه البنود.**


## v1.0.6 follow-up hardening
- Added RLS to `role_permissions`, inheriting visibility and write permissions from the referenced role.
- Added tenant-scoped audit insert policy and immutable platform-admin audit access.
- Added transaction-local platform-admin RLS policies, activated by `require_superadmin` only after persisted user authorization.
- Added test coverage for platform-admin RLS, role permission isolation, and audit inserts; these live tests still require execution against the user's PostgreSQL/Redis services.
