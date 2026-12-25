# Ozones Core API — تقرير الإصلاحات (`FIX_REPORT_v1.0.4.md`)

تاريخ الإصدار: **2026-12-24**
الإصدار الأساسي: **`v1.0.3-FULL`** (`68` اختباراً: `66` نجاح، `2` تخطٍ، `0` فشل)
الإصدار المستهدف: **`v1.0.4-FULL`** (`77` اختباراً: `75` نجاح، `2` تخطٍ، `0` فشل)

---

## ملخص النطاق والقيود
نُفّذت إصلاحات تشغيلية وربط فعلي محددة دون إعادة بناء المشروع ودون تغيير معمارية **Modular Monolith** ودون إعادة فتح الوحدات المغلقة (Password/JWT/RLS/Ledger/Email/SSRF/Audit).

---

## 1. المهمة الأولى: دورة حياة الموارد (`FastAPI lifespan`) وصدق استجابات بريد المصادقة
- **الملف الجديد:** `app/core/lifecycle.py`
  - توفير `init_runtime_resources` و`close_runtime_resources` و`create_app_lifespan` و`_safe_close`.
  - تهيئة `app.state.redis_client` و`app.state.arq_pool` عند بدء التطبيق، مع إغلاق وتراجع آمن (rollback) لأي مورد مفتوح إذا فشلت تهيئة مورد لاحق، وإغلاق نظيف عند إيقاف التطبيق.
- **الملف المعدّل:** `app/main.py`
  - ربط `lifespan=create_app_lifespan(settings.REDIS_URL)` وتعيين القيم الابتدائية `app.state.redis_client = None` و`app.state.arq_pool = None`.
- **الملف المعدّل:** `app/modules/auth/router.py`
  - فحص النتيجة الفعلية `enqueue_result.get("status") == "enqueued"` في نقاط `register` و`resend-verification` و`forgot-password`.
  - عدم الادعاء كذباً بأن البريد جُدول عند تعذّر الطابور:
    - في `register`: إرجاع رسالة واضحة وقابلة لإعادة المحاولة عند فشل الإدراج في الطابور مع بقاء الحساب مُنشأً.
    - في `resend-verification` و`forgot-password`: إرجاع **`503 EMAIL_QUEUE_UNAVAILABLE`** عند إنشاء الرمز وفشل إدراج مهمة البريد، مع الحفاظ الكامل على حماية **Anti-Enumeration** للبريد غير المسجّل.

---

## 2. المهمة الثانية: Transactional Outbox حقيقي لإشعارات Webhooks
- **الهجرة الجديدة:** `migrations/versions/0007_v104_webhook_outbox_columns.py`
  - `revision = "0007_v104_webhook_outbox"`، `down_revision = "0006_v102_rls_tables"` (دون أي تعديل على الهجرات `0001`–`0006`).
  - إضافة أعمدة: `max_attempts`, `next_retry_at`, `delivered_at`.
  - إضافة القيد الفريد `uq_webhook_delivery_endpoint_event` وفهرس `ix_webhook_deliveries_status_next_retry`.
- **الملف المعدّل:** `app/modules/platform/models.py`
  - تحديث نموذج `WebhookDelivery` بالأعمدة الجديدة والقيد الفريد لمنع التكرار.
- **الملف المعدّل:** `app/modules/webhooks/dispatcher.py`
  - إضافة `compute_retry_backoff_seconds` و`build_outbox_deliveries` و`persist_webhook_outbox_records` و`mark_delivery_outcome` و`dispatch_pending_outbox_records` مع الإبقاء على `schedule_webhook_deliveries` للتوافق العكسي.
  - حفظ سجلات outbox بحالة معلّقة **داخل** معاملة قاعدة البيانات قبل `commit`، ثم الإرسال الانتهازي (best-effort) إلى ARQ بعد `commit` مع Exponential Backoff والحفاظ على حالة إعادة المحاولة وعدم فقدان الأحداث.
- **الملفان المعدّلان:** `app/modules/billing/service.py` و`app/modules/billing/router.py`
  - ربط `process_payment_webhook` و`cancel_subscription` بحفظ صفوف Outbox داخل نفس المعاملة قبل الإغلاق، ثم استدعاء `dispatch_pending_outbox_records` بعد `commit` مع تمرير `arq_pool=getattr(request.app.state, "arq_pool", None)`.

---

## 3. المهمة الثالثة: تفعيل Rate Limiting لمفاتيح API قبل تبعيات المسارات
- **الملف الجديد:** `app/modules/rate_limiting/api_key_limits.py`
  - `build_rate_limit_bucket`: إنشاء مفاتيح Redis مجزأة عبر SHA-256 بالصيغة `keyhash:<digest24>` (دون تخزين المفتاح الخام أو بادئته في Redis).
  - `APIKeyRateLimitCache` و`api_key_limit_cache`: كاش قصير الأجل مع دالة `invalidate(key_hash)`.
  - `create_api_key_limit_resolver`: قراءة حد معدل الطلبات لمفتاح `X-API-Key` داخل `RateLimitMiddleware` قبل تنفيذ Route Dependencies.
- **الملفان المعدّلان:** `app/modules/rate_limiting/limiter.py` و`app/main.py`
  - اعتماد `build_rate_limit_bucket` داخل محدّد المعدل، وربط `rate_limit_resolver` مباشرة في `RateLimitMiddleware`.
  - الحفاظ على `429` عند تجاوز الحد و`503 Fail-Closed` على المسارات الحساسة عند تعطل أو غياب Redis.
- **الملف المعدّل:** `app/modules/api_keys/router.py`
  - استدعاء `api_key_limit_cache.invalidate(...)` فور تنفيذ `revoke` أو `rotate` لمفتاح API.

---

## 4. إصلاح خلل كامن مكتشَف أثناء الاختبار (Latent Import Bug)
- **المشكلة المكتشفة:** `app/api/deps.py` كان يستورد اسماً غير موجود (`hash_secret`) من `app.security.crypto`، في حين أن الدالة الحقيقية هي **`hash_token`**.
- **الإصلاح:** استبدال `hash_secret` بـ `hash_token` في:
  - `app/api/deps.py`
  - `app/modules/rate_limiting/api_key_limits.py`
  - `tests/unit/test_v104_wiring_behavioral.py`

---

## 5. توحيد رقم الإصدار
- تحديث `APP_VERSION = "1.0.4"` في `app/config/settings.py` و`version = "1.0.4"` في `pyproject.toml`.

---

## 6. قائمة الملفات المضافة والمعدّلة في `v1.0.4`

### الملفات المضافة (7 ملفات)
1. `app/core/lifecycle.py`
2. `app/modules/rate_limiting/api_key_limits.py`
3. `migrations/versions/0007_v104_webhook_outbox_columns.py`
4. `tests/unit/test_v104_wiring_behavioral.py`
5. `FIX_REPORT_v1.0.4.md`
6. `TEST_REPORT_v1.0.4.md`
7. `REGRESSION_REPORT_v1.0.4.md`

### الملفات المعدّلة (15 ملفاً)
1. `app/main.py`
2. `app/modules/auth/router.py`
3. `app/modules/platform/models.py`
4. `app/modules/webhooks/dispatcher.py`
5. `app/modules/billing/service.py`
6. `app/modules/billing/router.py`
7. `app/modules/rate_limiting/limiter.py`
8. `app/modules/api_keys/router.py`
9. `app/api/deps.py`
10. `app/config/settings.py`
11. `pyproject.toml`
12. `docs/CHANGELOG.md`
13. `docs/KNOWN_ISSUES.md`
14. `README.md`
15. `PROJECT_STATUS.md`
