# Ozones Core API — تقرير الاختبارات (`TEST_REPORT_v1.0.4.md`)

تاريخ التنفيذ: **2026-12-24**
الإصدار: **`v1.0.4`**

---

## 1. الاختبارات المنفّذة فعلياً (داخل بيئة Sandbox)

| الفحص / الأمر | النتيجة الفعلية | التفاصيل |
|---|---|---|
| `python3 -m compileall -q app tests migrations scripts` | **نجاح (Exit 0)** | لا توجد أخطاء صياغة (Syntax Errors) في كامل المشروع. |
| فحص سلسلة هجرات Alembic (AST) | **نجاح** | سلسلة خطية سليمة من `0001` إلى `0007`: `0001_phase3_identity` (`None`) <- `0002_phase4_financial` <- `0003_phase5_platform` <- `0004_phase6_audit` <- `0005_v101_rls_force` <- `0006_v102_rls_tables` <- `0007_v104_webhook_outbox`. |
| فحص الاستيرادات الدائرية (AST DFS) | **نجاح** | `modules_scanned=111`, `cycles_found=0`. |
| `PYTHONPATH=. python3 -m unittest discover -s tests/unit` | **77 اختباراً: 75 نجاح، 2 تخطٍ، 0 فشل، 0 أخطاء** | زمن التنفيذ: `0.067s`. (+9 اختبارات سلوكية جديدة في `tests/unit/test_v104_wiring_behavioral.py`). |

### أسباب الاختبارات المتخطاة (`skipped=2`)
- `test_org_slug_validation` — تخطٍ بسبب غياب مكتبة `email-validator` في بيئة Sandbox.
- `test_register_schema_rejects_short_password` — تخطٍ بسبب غياب مكتبة `email-validator` في بيئة Sandbox.

### ما تغطيه الاختبارات السلوكية الجديدة (`tests/unit/test_v104_wiring_behavioral.py` — 9 اختبارات)
- تهيئة وإغلاق `app.state.redis_client` و`app.state.arq_pool` عبر `FastAPI lifespan` بما في ذلك التراجع النظيف عند فشل التهيئة.
- استجابات `register` و`resend-verification` و`forgot-password` الصادقة عند فشل إدراج مهمة البريد في ARQ (`503 EMAIL_QUEUE_UNAVAILABLE` لإعادة الإرسال والاستعادة مع حفظ Anti-Enumeration للبريد غير المسجّل).
- حفظ سجلات Transactional Outbox (`WebhookDelivery`) قبل الإرسال بعد `commit`، ومنع التكرار، وحساب Exponential Backoff، والاحتفاظ بحالة إعادة المحاولة عند تعذر الإرسال إلى ARQ.
- فرض حدود `RateLimitMiddleware` لمفاتيح `X-API-Key` باستخدام مفاتيح Redis مجزأة بـ SHA-256 (`keyhash:<digest24>` فقط دون تسريب المفتاح الخام)، وإبطال الكاش عند الإلغاء/التدوير (`revoke`/`rotate`)، وتطبيق `429` و`503 Fail-Closed`.

---

## 2. ما لم يتم اختباره حياً (بسبب قيود البيئة)

لم تتوفر الخدمات والأدوات التالية في بيئة Sandbox، ولذلك **لا يُدّعى نجاح أي اختبار حي يعتمد عليها**:
- `pytest` / `ruff` / `mypy`
- **PostgreSQL** الحي وتطبيق الهجرات الفعلية `0001`–`0007` واختبارات **RLS** بدور غير Superuser
- **Redis** الحي (`redis-server`)
- **ARQ Worker** الحي
- **SMTP** وإرسال البريد الفعلي
- **Docker** / **Docker Compose** / **Nginx**
- `pg_dump` / `pg_restore`
- `email-validator` و`pydantic_settings`

---

## 3. خلاصة الجاهزية
الإصدار **`v1.0.4`** اجتاز جميع فحوص التجميع الساكن وسلسلة الهجرات والاستيرادات الدائرية واختبارات الوحدة/السلوك المحلية (`75/77` نجاح، `2` skipped، `0` فشل)، لكنه **ليس جاهزاً بعد للإنتاج أو البيع التجاري** قبل تنفيذ مصفوفة الاختبارات الحية على بيئة PostgreSQL وRedis وARQ وSMTP وDocker حقيقية.
