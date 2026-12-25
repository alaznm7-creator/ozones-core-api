# Ozones Core API v1.0.6 — دليل الاختبارات

## أنواع الاختبارات
- `tests/unit/`: اختبارات منطق محلي لا تحتاج PostgreSQL أو Redis.
- `tests/integration/`: اختبارات API وتكامل PostgreSQL/Redis.
- `tests/security/`: اختبارات RLS، صلاحيات قاعدة البيانات، immutability وSSRF.
- `tests/e2e/`: دورة حياة متعددة المستأجرين.

## 1. اختبارات الوحدة فقط
```bash
PYTHONPATH=. python -m unittest discover -s tests/unit -v
```

## 2. تجهيز PostgreSQL بأدوار منفصلة
يجب أن تستخدم قاعدة اختبار منفصلة يمكن التخلص منها. لا تستخدم قاعدة بيانات إنتاج.

أنشئ قاعدة الاختبار أولاً بحساب PostgreSQL الإداري:
```bash
createdb -p 5432 -U YOUR_POSTGRES_ADMIN ozones_core_test
```

ثم أنشئ الحسابات. السكربت يحتاج صلاحيات PostgreSQL إدارية، ويجب تشغيله مرة واحدة لكل قاعدة:
```bash
export POSTGRES_DB=ozones_core_test
export POSTGRES_ADMIN_USER=YOUR_POSTGRES_ADMIN
export OZONES_MIGRATOR_PASSWORD="$(openssl rand -hex 32)"
export OZONES_APP_PASSWORD="$(openssl rand -hex 32)"
bash scripts/postgres/bootstrap_roles.sh
```

احتفظ بقيمتي `OZONES_MIGRATOR_PASSWORD` و`OZONES_APP_PASSWORD` في مدير أسرار محلي؛ لا ترسلهما في المحادثات ولا تحفظهما في Git. يستخدم السكربت حساب PostgreSQL الإداري المحلي عبر Unix socket، ثم ينقل ملكية الجداول القديمة في مخطط `public` إلى حساب الترحيلات عند الحاجة، دون نقل ملكية قاعدة البيانات.

الأدوار الناتجة:
- `ozones_migrator`: حساب ترحيلات منفصل، مالك مخطط `public` والجداول المنشأة بالترحيلات، غير Superuser، وله `BYPASSRLS` لإجراء ترحيلات البيانات عبر جميع المستأجرين. لا يوضع في إعدادات API أو Worker.
- `ozones_app`: حساب API/Worker، ليس مالك الجداول، ليس Superuser، ولا يملك `BYPASSRLS`.
- `ozones_webhook_resolver`: دور `NOLOGIN` بصلاحية `BYPASSRLS`، يملك فقط صلاحية قراءة `organization_id` و`provider_reference` من جدول `payments`، ويمتلك دالة resolver الأمنية فقط.

## 3. متغيرات بيئة الاختبار
بعد تفعيل البيئة الافتراضية وتثبيت `requirements-dev.txt`، اضبط متغيرات البيئة التالية. يستخدم المشروع Psycopg 3 لكل من SQLAlchemy async وAlembic sync حتى لا يحتاج إلى asyncpg منفصل:
```bash
export ENVIRONMENT=testing
export SECRET_KEY="$(openssl rand -hex 32)"
export JWT_SECRET_KEY="$(openssl rand -hex 32)"
export DATABASE_URL='postgresql+psycopg://ozones_app:APP_PASSWORD@127.0.0.1:5432/ozones_core_test'
export TEST_DATABASE_URL="$DATABASE_URL"
export DATABASE_URL_SYNC='postgresql+psycopg://ozones_migrator:MIGRATOR_PASSWORD@127.0.0.1:5432/ozones_core_test'
export REDIS_URL='redis://127.0.0.1:6379/1'
export TEST_REDIS_URL="$REDIS_URL"
export PAYMENT_DEFAULT_PROVIDER=mock
export EMAIL_BACKEND=mock
export DB_POOL_SIZE=2
export DB_MAX_OVERFLOW=2
```

`TEST_DATABASE_URL` هو حساب التطبيق المقيد؛ لا تضع فيه حساب المهاجر. `TEST_REDIS_URL` يجب أن يشير إلى قاعدة Redis مخصصة للاختبارات؛ fixture الاختبار ينفذ `FLUSHDB` على رقم قاعدة Redis المحدد فقط.

## 4. تطبيق الهجرات وتشغيل الاختبارات الحية
```bash
alembic upgrade head
pytest -v
```

اختبارات pytest الحية تتخطى نفسها إذا لم تضبط `TEST_DATABASE_URL` و`TEST_REDIS_URL`، ولا تستخدم قاعدة بيانات التطبيق الافتراضية بصمت. اختبارات RLS تتحقق من أن دور الاتصال ليس Superuser ولا BYPASSRLS ولا مالك الجدول.

## 5. فحوص الجودة
```bash
ruff check app tests migrations scripts
mypy app
python -m compileall -q app tests migrations scripts
pip-audit -r requirements.txt
```

## ملاحظة خاصة بـ Termux / Android
شغّل PostgreSQL وRedis بنسخ Termux الأصلية خارج Ubuntu PRoot، ولا تنفذ `initdb` أو تشغّل خوادم قواعد البيانات داخل PRoot على الهاتف. يمكن تشغيل Python داخل Termux أو Ubuntu PRoot كعميل يتصل بالخدمات المحلية؛ يجب أولاً التحقق من وصول PRoot إلى `127.0.0.1:5432` و`127.0.0.1:6379`. استخدم قاعدة اختبار منفصلة مثل `ozones_core_test` ولا تستخدم قاعدة التطبيق الشخصية. يتطلب اتصال TCP كلمات مرور أدوار قاعدة البيانات. يفضّل إبقاء `DB_POOL_SIZE=2` و`DB_MAX_OVERFLOW=2`، وعدم تشغيل load tests أو أكثر من عامل واحد على جهاز محدود الذاكرة. لا تشغّل سكربت الاختبارات الحية قبل إنشاء أدوار `ozones_migrator` و`ozones_app` وتهيئة قاعدة الاختبار بالهجرات.
