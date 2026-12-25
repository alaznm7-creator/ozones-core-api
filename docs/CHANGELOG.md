# Changelog

## v1.0.6 — 2026-12-25
- فصل أدوار قاعدة البيانات إلى bootstrap/migrator/runtime وresolver محدود، مع منع صلاحيات Superuser/BYPASSRLS عن حساب التطبيق.
- تأمين `resolve_payment_tenant` بتثبيت `search_path`، ومالك `NOLOGIN` محدود القراءة، وإلغاء EXECUTE عن PUBLIC.
- إضافة سياسات RLS المفقودة لـ `roles` و`role_permissions` و`email_delivery_logs`، وإتاحة إدراج سجلات التدقيق للمؤسسة الحالية أو لمسار platform-superadmin المعتمد، مع إبقائها غير قابلة للتعديل والحذف.
- إضافة سياق RLS transaction-local لمسارات superadmin بعد التحقق من صلاحية المستخدم، مع سياسات صريحة للقراءة والإدارة عبر المؤسسات؛ وحصر كتالوج `permissions` في SELECT ومنع إسناد system permissions إلى أدوار المؤسسات من قاعدة البيانات نفسها.
- استبدال اختبارات `NotImplementedError` باختبارات PostgreSQL فعلية لعزل المستأجرين وصلاحيات RLS وrollback الدفع.
- إصلاح fixtures لتستخدم TEST_DATABASE_URL/TEST_REDIS_URL وخدمات Redis/ARQ الحقيقية، مع جلسة مستقلة لكل طلب لدعم اختبارات التزامن.
- توحيد اتصال SQLAlchemy async وAlembic sync على Psycopg 3 وإزالة الاعتماد المنفصل على asyncpg؛ تحديث قيود argon2-cffi وcryptography والإصدار إلى 1.0.6.
- تحويل المشروع إلى Apache License 2.0 مع NOTICE وحقوق نشر وسياسة علامة تجارية منفصلة.
- إضافة bootstrap role scripts وDocker migration job وCI باستخدام حساب التطبيق المقيد.

Ozones Core API — سجل التغييرات (CHANGELOG)

## `v1.0.5` — إكمال الربط التشغيلي لـ API Keys وWebhook Outbox وRedis/ARQ (2026-12-24)
- **API Key Rate Limiting وRLS:** استبدال factory غير الموجود بـ `AsyncSessionLocal`، وضبط `app.api_key_lookup_hash` محلياً للمعاملة قبل الاستعلام، وإضافة سياسة SELECT محدودة بالهاش في الهجرة `0008_v105_rate_limit_and_outbox`، وإرجاع `503` عند فشل resolver دون تسريب بيانات المفتاح.
- **Transactional Outbox والاستعادة:** إضافة `dispatch_due_webhook_outbox` كمسار استرداد دوري ضمن ARQ cron؛ فحص المؤسسات النشطة، تحديد السجلات المستحقة أو المنتهية leases باستخدام `FOR UPDATE SKIP LOCKED`، وإعادة جدولة السجلات العالقة. الهجرة تنقل سجلات `v1.0.4` القديمة `enqueued`/`delivering` التي لا تحمل lease إلى `pending_retry`.
- **عامل Webhooks:** نقل مهام التسليم الجديدة إلى `delivery_id` و`organization_id` فقط؛ تحميل payload والسر المشفر من DB داخل العامل؛ تسجيل `delivering` مع lease ثم حفظ success/failure وattempts وbackoff وإزالة lease. فشل فك التشفير يسجل كفشل قابل لإعادة المحاولة بدلاً من ترك السجل عالقاً.
- **منع تصادم إعادة المحاولة:** توليد dispatch token فريد لكل محاولة Queue، لتجنب اصطدام retry بمعرّف ARQ سابق محتفظ بنتيجته. التسليم يبقى at-least-once ويجب أن يزيل المستقبِل التكرار عبر `event_id`.
- **Redis/ARQ والجاهزية:** فحص ping للموارد أثناء startup، readiness حي يعيد `503` عند عدم اتصال Redis أو ARQ، وقراءة Worker Redis settings من `REDIS_URL`، مع تنقيح رسائل أخطاء startup من تفاصيل الاتصال.
- **البريد:** إبقاء استجابات resend/forgot-password عامة لمنع كشف وجود الحساب، وعدم ادعاء نجاح الإرسال/الجدولة.
- **إصلاحات مساندة:** تصحيح `AsyncSessionFactory` alias و`reconcile_ledger_task`، تحديث `APP_VERSION`/`.env.example`/`pyproject.toml`، وإكمال مفاتيح `qualname` في `alembic.ini` حتى تعمل أوامر Alembic.
- **الاختبارات:** إضافة اختبارات إصلاحات v1.0.5. النتيجة الحالية: `compileall` ناجح، وAST لـ111 وحدة دون دورات، و`unittest` **90/90 ناجحة**؛ Alembic history وSQL Offline وShell syntax ناجحة. لم تتوفر خدمات PostgreSQL/Redis/ARQ حقيقية.


## `v1.0.4` — إصلاحات الربط التشغيلي وTransactional Outbox وكاش Rate Limiting (2026-12-24)
- **دورة حياة التطبيق وصدق استجابات بريد المصادقة:**
  - إضافة `app/core/lifecycle.py` (`init_runtime_resources`, `close_runtime_resources`, `create_app_lifespan`, `_safe_close`) وربطه في `app/main.py` لتهيئة وإغلاق `app.state.redis_client` و`app.state.arq_pool` مع تراجع آمن عند الفشل.
  - تحديث `app/modules/auth/router.py` (`register`, `resend-verification`, `forgot-password`) لفحص `enqueue_result.get("status") == "enqueued"` وإرجاع `503 EMAIL_QUEUE_UNAVAILABLE` عند تعذر الطابور في إعادة الإرسال والاستعادة مع حفظ Anti-Enumeration.
- **Transactional Outbox للـ Webhooks:**
  - إنشاء الهجرة الجديدة `migrations/versions/0007_v104_webhook_outbox_columns.py` (`down_revision = "0006_v102_rls_tables"`) دون تعديل `0001`–`0006` لإضافة `max_attempts` و`next_retry_at` و`delivered_at` والقيد الفريد `uq_webhook_delivery_endpoint_event` وفهرس `ix_webhook_deliveries_status_next_retry`.
  - تحديث `WebhookDelivery` في `app/modules/platform/models.py` وترقية `app/modules/webhooks/dispatcher.py` (`compute_retry_backoff_seconds`, `build_outbox_deliveries`, `persist_webhook_outbox_records`, `mark_delivery_outcome`, `dispatch_pending_outbox_records`).
  - تحديث `app/modules/billing/service.py` (`process_payment_webhook`, `cancel_subscription`) و`app/modules/billing/router.py` لحفظ Outbox داخل المعاملة ثم الإرسال الانتهازي بعد `commit`.
- **Rate Limiting لمفاتيح API:**
  - إضافة `app/modules/rate_limiting/api_key_limits.py` بمفاتيح Redis مجزأة SHA-256 (`keyhash:<digest24>`) وكاش قصير الأجل (`api_key_limit_cache`) مع إبطال عند الإلغاء/التدوير في `app/modules/api_keys/router.py`.
  - تحديث `app/modules/rate_limiting/limiter.py` وربط `rate_limit_resolver` في `RateLimitMiddleware` داخل `app/main.py`.
- **إصلاح كامن:** تصحيح استيراد `hash_secret` غير الموجود إلى `hash_token` في `app/api/deps.py` و`app/modules/rate_limiting/api_key_limits.py`.
- **الاختبارات والتقارير:** إضافة `tests/unit/test_v104_wiring_behavioral.py` (**77 اختباراً: 75 نجاح، 2 تخطٍ، 0 فشل**) وإصدار `FIX_REPORT_v1.0.4.md` و`TEST_REPORT_v1.0.4.md` و`REGRESSION_REPORT_v1.0.4.md`.
- **الإصدار:** تحديث `APP_VERSION` و`pyproject.toml` والوثائق إلى `1.0.4`.

## `v1.0.3` — إصلاحات برمجية مضبوطة واختبارات سلوكية (2026-12-24)
- **البريد الإلكتروني وARQ:** فصل `get_settings()` لتكون lazy في `app/workers/arq_worker.py`، إضافة `app/workers/queue.py` (`enqueue_email_task`, `enqueue_webhook_delivery`)، ربط `register` / `resend-verification` / `forgot-password` في `app/modules/auth/router.py`، وحفظ `result.status` الحقيقي (`mocked` مقابل `sent`).
- **Webhooks وARQ:** إضافة `app/modules/webhooks/dispatcher.py` (`schedule_webhook_deliveries`) مع ترشيح الأحداث النشطة، منع التكرار، وعدم فقدان الأحداث عند تعذر الطابور (`pending_retry`).
- **Rate Limiting:** تطبيق `Fail-Closed (503)` عند غياب أو تعطل Redis على المسارات الحساسة عبر `evaluate_rate_limit()` ودعم `limit_resolver` المسبق لحدود `APIKey`.
- **API Keys:** إضافة `app/modules/api_keys/auth.py` (`validate_api_key_record`) وربطه في `app/api/deps.py`.
- **SSRF وHTTPS:** إتاحة حقن `dns_resolver` و`http_transport` في `deliver_webhook_task` لإثبات تثبيت IP وحفظ `Host`/`sni_hostname` ومنع `302 Redirect` سلوكياً.
- **الاختبارات:** إضافة `tests/unit/test_v103_behavioral.py` (9 اختبارات سلوكية حقيقية)؛ النتيجة النهائية: **66 نجاحاً، 2 تخطٍ، 0 فشل**.
- **الإصدار:** توحيد الإصدار إلى `1.0.3` في `settings.py` و`pyproject.toml` والوثائق.

## `v1.0.2` — إصلاحات مضبوطة ومنع التراجعات البرمجية (2026-12-24)
- **A. PostgreSQL RLS وعزل المؤسسات:**
  - إنشاء هجرة جديدة `migrations/versions/0006_v102_fix_rls_force_tables.py` (دون تعديل `0001`–`0005`) لتصحيح أسماء الجداول الحقيقية (`team_members`، `organization_invitations`، `stored_files`، `email_delivery_logs`) وتطبيق `ENABLE` و`FORCE ROW LEVEL SECURITY` صراحةً.
  - تقديم `apply_tenant_rls_context` في `app/api/deps.py` (`get_tenant_context`) و`app/modules/auth/service.py` (`AuthService.login`) **قبل** الاستعلام عن `OrganizationMembership` المحمي بـ RLS.
- **B. البريد والإشعارات:**
  - إصلاح استدعاء مزود البريد في `app/workers/arq_worker.py` من `provider.send(...)` (غير موجودة) إلى `provider.send_email(recipient=..., subject=..., body_text=...)`.
  - فحص `result.status == "failed"` ورفع استثناء صريح حتى يُنفّذ ARQ إعادة المحاولة وDead-Letter Queue.
- **C. Webhooks وSSRF:**
  - الحفاظ على اسم النطاق الأصلي في TLS SNI والتحقق من شهادة HTTPS (`extensions={"sni_hostname": orig_hostname}` مع `verify=True`) أثناء الاتصال المباشر بـ `pinned_ip` في `deliver_webhook_task` لمنع DNS rebinding مع الإبقاء على `follow_redirects=False`.
- **D. Rate Limiting وAPI Keys:**
  - إضافة سياسة **Fail-Closed (`503 RATE_LIMIT_UNAVAILABLE`)** عند تعطل Redis على المسارات الحساسة (`/api/v1/auth/login`, `register`, `forgot-password`, `reset-password`, `/api/v1/billing/payments`) مع الإبقاء على Fail-Open للمسارات غير الحساسة، ودعم `request.state.rate_limit_per_minute`.
- **E & F. سلامة المدفوعات والاشتراكات:**
  - الحفاظ الكامل على ذرية `process_payment_webhook` (`commit=False` + `rollback`) وعلى قيود `SubscribeRequest` (`extra="forbid"`) والتحقق الخادمي من الكوبونات.
- **الإصدار ومنع التراجع:**
  - توحيد الإصدار إلى `1.0.2` في `app/config/settings.py` و`pyproject.toml` والوثائق.
  - إضافة `tests/unit/test_v102_regressions.py` وتحديث فحص تطابق الإصدار في `test_v101_fixes.py` بعد رصد فشل التراجع.

## `v1.0.1` — الإصلاحات الأمنية والوظيفية المركزة (2026-12-24)
- **KI-003 (عزل المؤسسات وPostgreSQL RLS):**
  - إنشاء هجرة جديدة **`migrations/versions/0005_v101_rls_force_and_hardening.py`** لتفعيل `FORCE ROW LEVEL SECURITY` على جميع الجداول المرتبطة بالمؤسسات (دون تعديل الهجرات السابقة `0001`–`0004`).
  - تقديم استدعاء `apply_tenant_rls_context(session, org_id)` في `app/api/deps.py` **قبل** الاستعلام عن جداول RBAC المحمية بسياسات RLS (`UserRole`).
- **KI-008 (حماية الأسعار والخصومات والضرائب):**
  - إزالة `discount_amount` و`tax_rate_percent` من `SubscribeRequest` العام وتفعيل `extra="forbid"`.
  - إضافة حساب الكوبونات خادمياً (`resolve_server_coupon_discount`) ومنع الفواتير والمبالغ السالبة في `app/modules/billing/rules.py`.
  - إضافة `AdminSubscribeOverrideRequest` ونقطة النهاية `POST /api/v1/billing/admin/subscriptions/override` المحصورة بـ `require_superadmin`.
- **سلامة الدفتر المالي والمدفوعات:**
  - إضافة معامل `commit: bool = True` إلى `LedgerService.post_journal_entry`.
  - توحيد تحديث الدفع والفاتورة والاشتراك وحدث Webhook وترحيل القيد المالي داخل **معاملة قاعدة بيانات ذرية واحدة** في `BillingService.process_payment_webhook`، مع التراجع الكامل ورفض التأكيد عند غياب حسابات `CASH`/`REVENUE`.
- **حماية SSRF ومنع DNS Rebinding:**
  - ترقية `app/modules/webhooks/ssrf.py` لإضافة فحص DNS (`socket.getaddrinfo`) وحظر عناوين IPv4-mapped IPv6 وCGNAT (`100.64.0.0/10`) و`0.0.0.0`، وإرجاع `(validated_url, pinned_ip)` مع دالة `validate_redirect_blocked`.
- **المهام الخلفية (`ARQ`) والإشعارات:**
  - ترقية `app/workers/arq_worker.py`: إرسال بريد فعلي عبر `EMAIL_BACKEND` مع idempotency، وتوصيل Webhooks مرتبطاً بعنوان IP المثبّت (`follow_redirects=False` + منع التحويلات)، ومطابقة فعلية للدفتر المالي في `reconcile_ledger_task`، وتسجيل Dead-Letter Queue (`dlq:*`) عند استنفاد المحاولات.
- **API Keys وRate Limiting:**
  - تفعيل المصادقة الفعلية بمفتاح `X-API-Key` داخل `app/api/deps.py` (فحص `hash_secret`، الانتهاء، الإلغاء، ومطابقة المؤسسة وتطبيق RLS).
  - إصلاح تفرد أعضاء نافذة Redis في `app/modules/rate_limiting/limiter.py` باستخدام `uuid4().hex` وإضافة `RateLimitMiddleware` وربطها في `app/main.py`.
- **Alembic والإصدارات:**
  - إضافة `app.modules.files.models` و`app.modules.notifications.models` في `migrations/env.py`.
  - توحيد الإصدار إلى **`1.0.1`** في `app/config/settings.py` و`pyproject.toml` والوثائق.

## `v1.0.0` — التجميع النهائي والتسليم التجاري (2026-12-23 / 2026-12-24)
- إكمال التوثيق التجاري والتقني، `LICENSE`، `scripts/seed_demo.py`، اختبارات الأمان وE2E، وتجميع `ozones-core-api-v1.0.0-FULL.zip` (171 ملفاً).

## `v0.5.0-phase6` — الأمان التشغيلي والتدقيق والإدارة والتحليلات والنسخ الاحتياطي
- إغلاق `KI-009` بتشفير `Fernet`/`MultiFernet` وتدوير المفاتيح والأسرار.
- إضافة `audit`، `admin`، `analytics`، وهجرة `0004_phase6_audit`، وسكربتات النسخ الاحتياطي المشفر للملفات.

## `v0.4.0-phase5` — خدمات المنصة ومعالجة `KI-006`/`KI-007`
- إضافة `files`، `notifications`، `api_keys`، `webhooks`، `rate_limiting`، `arq_worker`، وهجرة `0003_phase5_platform`.

## `v0.3.0-phase4` — الاشتراكات والفوترة والدفتر المالي المزدوج
- إضافة `billing`، `ledger`، `integrations/payments`، وهجرة `0002_phase4_financial`.

## `v0.2.0-phase3` — الهوية والمؤسسات والصلاحيات
- إضافة `auth`، `users`، `organizations`، `rbac`، وهجرة `0001_phase3_identity`.

## `v0.1.0` — المراحل التأسيسية (0–2)
- تدقيق البيئة، المعمارية، Docker Compose، Nginx، CI، الصحة والمقاييس.
