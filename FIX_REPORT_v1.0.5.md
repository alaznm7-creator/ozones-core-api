# Ozones Core API — Fix Report `v1.0.5`

تاريخ التنفيذ: 2026-12-24  
المصدر: `ozones-core-api-v1.0.4-FULL.zip`  
الهدف: إغلاق فجوات API Key Rate Limiting وTransactional Webhook Outbox وRedis/ARQ/Health، مع إصلاح النقطتين الصغيرتين.

## 1. API Key Rate Limiting وRLS

**المشكلة:** lookup حد المفتاح كان يعتمد على اسم `AsyncSessionFactory` غير الموجود، كما أن `api_keys` محمي بـ `FORCE ROW LEVEL SECURITY` ولا يتوفر tenant context قبل التحقق من API Key. كذلك لم يكن فشل Resolver مضموناً أن يتحول إلى `503`.

**الإصلاحات:**
- أضيف alias متوافق `AsyncSessionFactory = AsyncSessionLocal` في `app/database/session.py`، مع اعتماد lookup على `AsyncSessionLocal` مباشرة.
- أضيفت الهجرة `0008_v105_rate_limit_and_outbox.py` بسياسة SELECT محدودة على `api_keys`، لا تسمح بإرجاع الصف إلا عندما يطابق `key_hash` قيمة `app.api_key_lookup_hash` التي تضبطها العملية نفسها داخل المعاملة. بقي استعلام التطبيق مقيداً بعمود `rate_limit_per_minute` وبحالة المفتاح غير الملغى وغير المنتهي.
- يستخدم Middleware الحد المحسوب قبل Route Dependencies، ويتعامل مع استثناء Resolver باستجابة `503 API_KEY_RATE_LIMIT_UNAVAILABLE` دون تسجيل قيمة المفتاح أو الهاش.
- حُذف الاعتماد على `request.state.rate_limit_per_minute` الذي يصل متأخراً عن توقيت Middleware.
- يستمر Redis bucket باستخدام تجزئة المفتاح، وليس المفتاح الخام أو Prefix منه.
- عُدلت رسائل خطأ Redis لتسجل نوع الاستثناء فقط دون نص قد يحتوي تفاصيل اتصال.

**الملفات:** `app/modules/rate_limiting/api_key_limits.py`، `app/modules/rate_limiting/limiter.py`، `app/database/session.py`، `migrations/versions/0008_v105_rate_limit_and_outbox.py`.

## 2. Transactional Webhook Outbox

**المشكلة:** لم يكن هناك استرداد دوري موثوق لسجلات Outbox العالقة، والعامل لم يكن يحدث حالة `WebhookDelivery` بعد تنفيذ الطلب، كما أن الترحيل من معاملة إلى أخرى كان يحتاج إعادة ضبط RLS context. وكانت معرّفات ARQ الثابتة قد تمنع جدولة retry جديد إذا ظل ناتج مهمة سابقة محفوظاً.

**الإصلاحات:**
- أضيف `lease_expires_at` إلى نموذج `WebhookDelivery` والهجرة `0008` مع فهرس له.
- أضيفت `dispatch_due_webhook_outbox()` لاسترداد السجلات المستحقة (`pending`/`pending_retry`) والسجلات التي انتهت leases الخاصة بها (`enqueued`/`delivering`).
- يجري الاكتشاف الأولي للمؤسسات النشطة، ثم يطبّق `apply_tenant_rls_context` لكل مؤسسة قبل قراءة Outbox ونقاط Webhook التابعة لها.
- تستخدم قراءة سجلات الاسترداد `FOR UPDATE SKIP LOCKED` لمنع أكثر من poller من حجز السجل نفسه بالتزامن.
- أضيفت مهمة ARQ دورية `dispatch_webhook_outbox_task` ضمن `WorkerSettings.cron_jobs` مع تشغيل عند بدء العامل.
- مهام التسليم الجديدة تحمل `delivery_id` و`organization_id` فقط؛ يتم تحميل payload وفك تشفير signing secret داخل العامل من قاعدة البيانات، فلا تُرسل هذه البيانات ضمن ARQ job arguments.
- العامل يضع الحالة `delivering` ويحجز lease قبل الاتصال الخارجي، ثم يسجل `delivered` أو `pending_retry` أو `failed`، وعدد المحاولات، وHTTP status، ووقت إعادة المحاولة، ويمسح lease.
- أخطاء فك التشفير/الإعداد/الاتصال تسجل نتيجة فشل قابلة لإعادة المحاولة بدلاً من ترك السجل عالقاً في `delivering` بلا نتيجة.
- عند فشل Queue لا يزداد عداد محاولات التسليم؛ فشل Enqueue ليس محاولة HTTP.
- كل dispatch دائم يحصل على token فريد في ARQ job ID حتى لا يتصادم retry مع Job ID سابق لنفس الحدث.
- عالجت الهجرة السجلات القديمة من `v1.0.4` التي كانت حالتها `enqueued` أو `delivering` بلا lease، وحولتها إلى `pending_retry` لتدخل دورة الاسترداد.
- بقيت مسارات التسليم القديمة للتوافق مع الوظائف المسجلة سابقاً، بينما تستخدم الأحداث الجديدة المسار الدائم بالمعرفات.

**مهم:** ضمان التسليم هو **at-least-once**. إذا قبل الطرف الآخر الطلب ثم تعطل العامل قبل حفظ `delivered`، قد يعيد النظام الإرسال بعد انتهاء lease. يجب على المستقبِل إزالة التكرار باستخدام `event_id`؛ لا ندعي exactly-once.

**الملفات:** `app/modules/webhooks/dispatcher.py`، `app/workers/queue.py`، `app/workers/arq_worker.py`، `app/modules/platform/models.py`، `migrations/versions/0008_v105_rate_limit_and_outbox.py`.

## 3. Redis وARQ وHealth وAuth responses

**الإصلاحات:**
- دورة حياة التطبيق تتحقق من `ping()` لاتصال Redis وARQ عند التهيئة، وتغلق المورد عند فشل التهيئة أو عند إيقاف التطبيق.
- `/health/ready` يعيد `200 ready` فقط عندما ينجح ping لكلا الموردين، وإلا يعيد `503 not_ready` مع حالة كل dependency.
- تم استثناء مسارات health والـ metrics حتى مع وجود API version prefix من RateLimitMiddleware كي لا يحجب فحص الجاهزية نفسه.
- WorkerSettings يقرأ `REDIS_URL` لإعداد ARQ CLI؛ إذا لم تتوفر مكتبة ARQ في بيئة الفحص، يبقى استيراد الوحدة قابلاً للاختبار، ولا يعني ذلك أن العامل يعمل دون ARQ في الإنتاج.
- رسائل startup/shutdown لا تطبع نصوص الاستثناءات التي قد تكشف بيانات اتصال.
- مسارات `resend-verification` و`forgot-password` تحافظ على رد موحد لمنع account enumeration، ولا تدعي أن الرسالة أُرسلت أو وُضعت بالطابور عندما لم يتأكد ذلك. التسجيل يوضح صراحةً عند تعذر جدولة رسالة التحقق.

**الملفات:** `app/core/lifecycle.py`، `app/api/v1/health.py`، `app/main.py` (لا تغيير في هذا الملف ضمن النسخة النهائية)، `app/modules/auth/router.py`، `app/modules/rate_limiting/limiter.py`، `app/workers/arq_worker.py`.

## 4. الإصلاحات الصغيرة واكتشاف لازم للهجرات

- تم إضافة alias `AsyncSessionFactory` وتوحيد العامل إلى `AsyncSessionLocal` في `reconcile_ledger_task`.
- تم تحديث `APP_VERSION` إلى `1.0.5` في `app/config/settings.py` و`.env.example` و`pyproject.toml`.
- إصلاح `alembic.ini`: أضيف `qualname` لقسمي logger `sqlalchemy` و`alembic`. كان نقصهما يؤدي إلى `KeyError: 'qualname'` عند تشغيل أوامر Alembic، لذلك كان هذا الإصلاح ضرورياً لتوليد/تطبيق الهجرات بصورة عملية.

## 5. نتائج التنفيذ
- `compileall`: ناجح.
- `unittest`: 90/90 ناجحة، لا فشل ولا تخطٍّ.
- AST import graph: 111 وحدة، 249 علاقة import محلية، 0 دورات.
- `bash -n scripts/*.sh`: ناجح.
- `alembic history`: خطي حتى `0008_v105_rate_limit_outbox`.
- `alembic upgrade head --sql`: نجح في توليد SQL Offline لجميع الهجرات الثماني.
- لم تتوفر خدمات PostgreSQL/Redis/ARQ/SMTP أو Docker لإجراء تحقق حي. تعذر تشغيل pytest بسبب نقص `asyncpg`، كما لم تتوفر Ruff/Mypy.
