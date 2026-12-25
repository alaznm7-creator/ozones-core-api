# FIX_REPORT_v1.0.3 — Ozones Core API

نوع المهمة: إصلاحات برمجية محددة ومنع Regression (انطلاقاً من `ozones-core-api-v1.0.2-FULL.zip`).

## الإصلاحات الستة المنفذة

### 1. البريد الإلكتروني (`send_email_task` والجدولة)
- **السبب الجذري:** كان `arq_worker.py` يستورد `get_settings` في مستوى الوحدة مما منع استيراده واختباره دون `pydantic_settings`، كما لم تكن نقاط نهاية `register` / `resend-verification` / `forgot-password` مربوطة بدالة جدولة ARQ، وكان اختبار `test_send_email_task_idempotency` يفترض القيمة القديمة الخاطئة `"sent"` لـ `MockEmailProvider`.
- **الملفات المعدلة/المضافة:** `app/workers/arq_worker.py`، `app/workers/queue.py`، `app/modules/auth/router.py`، `tests/unit/test_v101_fixes.py`.
- **النتيجة:** استدعاء `send_email()` الصحيح، حفظ الفرق بين `"mocked"` و`"sent"`، رفع استثناء عند `"failed"` لإعادة المحاولة وDead-Letter Queue، وحذف مفتاح Idempotency عند الفشل. **أُثبت سلوكياً.**

### 2. Webhooks وARQ
- **السبب الجذري:** غياب موزع أحداث يربط أحداث Webhooks الفعلية بطابور ARQ مع الحفاظ على الأحداث عند تعذر الطابور.
- **الملفات المضافة:** `app/modules/webhooks/dispatcher.py`، `app/workers/queue.py`.
- **النتيجة:** ترشيح نقاط النهاية النشطة المطابقة للحدث، منع التكرار بـ `_job_id = webhook:{endpoint_id}:{event_id}`، وعدم فقدان الحدث عند فشل الطابور (`status="pending_retry"`). **أُثبت سلوكياً باستخدام `_FakeArqPool`.**

### 3. Rate Limiting
- **السبب الجذري:** كان تعذر وجود `redis_client` (`None`) يسمح بتجاوز الحماية حتى على المسارات الحساسة، كما لم تكن هناك دالة موحدة لاختبار السياسة أو resolver مسبق لحدود `APIKey`.
- **الملفات المعدلة:** `app/modules/rate_limiting/limiter.py`.
- **النتيجة:** تطبيق `Fail-Closed (503 RATE_LIMIT_UNAVAILABLE)` على المسارات الحساسة عند غياب أو تعطل Redis، ودعم `limit_resolver` قبل الفحص لتطبيق حدود كل API Key، مع إبقاء `Fail-Open` على المسارات غير الحساسة. **أُثبت سلوكياً.**

### 4. API Keys
- **السبب الجذري:** فصل منطق التحقق من حالة المفتاح وصلاحيته ومطابقته للمؤسسة لإتاحة الاختبار السلوكي المستقل وعدم تسريب `key_hash`.
- **الملفات المضافة/المعدلة:** `app/modules/api_keys/auth.py`، `app/api/deps.py`.
- **النتيجة:** التحقق الصارم من: المفتاح غير الصالح (`INVALID_API_KEY`)، الملغى (`API_KEY_REVOKED`)، المنتهي (`API_KEY_EXPIRED`)، والمؤسسة غير المطابقة (`TENANT_ACCESS_DENIED`) دون كشف أي أسرار. **أُثبت سلوكياً.**

### 5. SSRF وHTTPS
- **السبب الجذري:** كان اختبار توصيل Webhook بحاجة لدعم حقن `dns_resolver` و`http_transport` لإثبات تثبيت IP وحفظ `Host` و`sni_hostname` ومنع `302 Redirect` سلوكياً دون اتصال إنترنت خارجي.
- **الملفات المعدلة:** `app/workers/arq_worker.py` (مع الإبقاء على `app/modules/webhooks/ssrf.py`).
- **النتيجة:** **أُثبت سلوكياً عبر `httpx.MockTransport`**.

### 6. اختبارات Regression السلوكية
- **الملفات المضافة:** `tests/unit/test_v103_behavioral.py` (9 اختبارات سلوكية حقيقية بدون أي فحص نصي للكود).
- **الإصدار:** رُقّي إلى `1.0.3` في `app/config/settings.py` و`pyproject.toml` والوثائق.

## خارج نطاق المهمة (غير متحقق حياً)
PostgreSQL RLS الحقيقي، عزل المؤسسات على DB حقيقية، معاملات المدفوعات والتزامن الحقيقي، Redis/ARQ الحقيقيان، Docker Build/Deployment، SMTP الحقيقي، والنسخ الاحتياطي والاستعادة الحقيقية.
