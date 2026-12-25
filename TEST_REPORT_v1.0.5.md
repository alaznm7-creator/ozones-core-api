# Ozones Core API — Test Report `v1.0.5`

تاريخ: 2026-12-24  
بيئة التنفيذ: Python 3.13، SQLAlchemy 2.0.50، FastAPI 0.128.2، HTTPX 0.28.1، Pydantic Settings 2.14.1، pytest 9.0.2، Alembic متوفر.

## نتائج فعلية

| الاختبار | الأمر | النتيجة |
|---|---|---|
| Python compilation | `python -m compileall -q app tests migrations scripts` | نجاح، Exit 0 |
| Unit/behavioral suite | `PYTHONPATH=. python -m unittest discover -s tests/unit -q` | **90 ناجحاً، 0 فشل، 0 تخطٍ** |
| Shell syntax | `bash -n scripts/*.sh` | نجاح، Exit 0 |
| AST import graph | فحص وحدات `app/**/*.py` | 111 وحدة، 249 علاقة import محلية، 0 دورات |
| Alembic history | `alembic history` | نجاح، السلسلة خطية حتى `0008_v105_rate_limit_outbox` |
| Alembic offline SQL | `alembic upgrade head --sql` | نجاح، تم توليد SQL من `0001` إلى `0008` |

## الاختبارات الجديدة

أضيف `tests/unit/test_v105_repairs.py`، وتغطي اختبارات v1.0.5:
- تطبيق `app.api_key_lookup_hash` قبل lookup المحدود، وعدم وضع المفتاح الخام في SQL أو parameters.
- تحويل فشل Resolver إلى `503` عبر Middleware.
- تسليم Webhook الدائم بواسطة IDs فقط، وعدم تمرير payload أو signing secret إلى Queue.
- استخدام ARQ job ID مختلف لكل dispatch retry.
- عدم احتساب فشل Queue كمحاولة تسليم HTTP.
- تحديث status وattempts وlease عند تسجيل نتيجة التسليم.
- ربط وظيفة استرداد Outbox داخل WorkerSettings.
- فحص Redis وARQ فعلياً في Health readiness، وإرجاع `503` عند تعذرهما.
- تجاوز RateLimitMiddleware لمسارات health ذات API prefix.
- احتواء الهجرة على policy والـ lease ومعالجة سجلات `v1.0.4` القديمة.
- صحة إعدادات logging في `alembic.ini` وتوحيد version.

## Regression

أُعيد تشغيل نسخة `v1.0.4` الأصلية من الأرشيف في البيئة نفسها:
- v1.0.4 baseline: **77/77 ناجحة**.
- v1.0.5: **90/90 ناجحة**.
- لم يتم حذف اختبارات الوحدة السابقة؛ أضيفت تغطية جديدة.

## تعذر تشغيله أو التحقق منه

- `pytest -q`: لم يبدأ بسبب `ModuleNotFoundError: No module named 'asyncpg'` أثناء import في `tests/conftest.py`.
- Ruff وMypy غير مثبتين.
- Docker وPostgreSQL/`psql` و`pg_dump` وRedis server غير متوفرة.
- ARQ وRedis Python package غير متوفرين في Sandbox؛ لذلك WorkerSettings وcron لم يُشغّلا على Redis فعلي.
- SMTP حقيقي، HTTPS Webhook endpoint، واختبارات تزامن/تعطل واستعادة فعلية لم تُنفذ.

## الحكم
هذه نتائج فحص كود واختبارات محلية ومحاكاة. نجاح Alembic offline يثبت إمكانية بناء SQL من سلسلة الهجرات، لكنه لا يثبت تطبيقها على PostgreSQL. **لا تصف هذه النسخة بأنها Production-ready أو جاهزة للبيع حتى تُنفذ اختبارات الخدمات الحقيقية على VPS/بيئة اختبار.**
