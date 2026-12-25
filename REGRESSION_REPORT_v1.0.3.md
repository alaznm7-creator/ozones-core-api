# REGRESSION_REPORT_v1.0.3 — Ozones Core API

## 1. خط الأساس قبل بدء تعديلات `v1.0.3` (على `v1.0.2`)
- الأمر: `PYTHONPATH=. python3 -m unittest discover -s tests/unit`
- النتيجة: **`Ran 59 tests in 0.043s — OK (skipped=4)`** (`55` نجاحاً، `4` تخطٍ، `0` فشل).

## 2. الإخفاقات والتراجعات التي رُصدت وعولجت أثناء التنفيذ
1. **`test_v101_fixes.py::test_send_email_task_idempotency`:**
   - **سبب الفشل الأول:** بعد إزالة `pydantic_settings` من مستوى الاستيراد الأعلى، شُغّل الاختبار فعلياً لأول مرة وفشل لأنه لم يمرر `email_provider` داخل `ctx`، فاستدعى `_build_default_email_provider()`.
   - **سبب الفشل الثاني:** بعد تمرير `MockEmailProvider()`، فشل التوقع القديم `'sent' != 'mocked'`.
   - **المعالجة:** تمرير `MockEmailProvider()` صراحةً وتصحيح التوقع إلى `"mocked"` لأن المزود الوهمي يجب ألا يدّعي `"sent"`.
2. **`test_v102_regressions.py::test_arq_worker_preserves_sni_hostname_and_blocks_redirects`:**
   - **السبب:** فحص نصي جامد يبحث عن `verify=True` بينما أصبح الوسيط قاموسياً `"verify": True`.
   - **المعالجة:** تحديث الفحص ليقبل الصيغتين مع بقاء الاختبار السلوكي الكامل في `test_v103_behavioral.py`.
3. **`test_v102_regressions.py::test_middleware_returns_503_on_sensitive_redis_failure`:**
   - **السبب:** فحص نصي جامد يبحث عن `status_code=503` بينما نُقلت القيمة إلى `evaluate_rate_limit()` كـ `return False, 503`.
   - **المعالجة:** تحديث الفحص ليقبل الصيغة الجديدة مع بقاء الاختبار السلوكي المباشر في `test_v103_behavioral.py`.

## 3. النتيجة النهائية بعد المعالجة
- الأمر: `PYTHONPATH=. python3 -m unittest discover -s tests/unit`
- النتيجة: **`Ran 68 tests in 0.031s — OK (skipped=2)`** (`66` نجاحاً، `2` تخطٍ، `0` فشل، `0` أخطاء).
- التحسن الصافي: **`+11` اختباراً ناجحاً**، وانخفض التخطّي من `4` إلى `2` (فقط اختبارا `email-validator` غير المتوفر في البيئة)، و**0 اختبارات محذوفة**.
