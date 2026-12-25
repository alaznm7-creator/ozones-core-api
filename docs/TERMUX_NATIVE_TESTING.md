# تشغيل اختبارات Ozones Core API على Termux

هذا الدليل يستخدم PostgreSQL وRedis الأصليين في Termux، وليس خدمات داخل Ubuntu PRoot. استخدم قاعدة اختبار يمكن حذفها، ولا تستخدم بيانات إنتاج.

## 1. تشغيل الخدمات في Termux

شغّل PostgreSQL مرة واحدة إذا لم يكن يعمل:

```bash
pg_ctl -D "$PREFIX/var/lib/postgresql" \
  -l "$PREFIX/var/lib/postgresql/server.log" \
  -o "-h 127.0.0.1 -p 5432 -c max_connections=20 -c shared_buffers=64MB" start
pg_isready -h 127.0.0.1 -p 5432
```

وشغّل Redis إذا لم يكن يعمل:

```bash
redis-server --daemonize yes --bind 127.0.0.1 --port 6379 --save "" --appendonly no
redis-cli -h 127.0.0.1 -p 6379 ping
```

إذا كان الخادم يعمل بالفعل، لا تشغّل نسخة ثانية على المنفذ نفسه.

## 2. إنشاء قاعدة اختبار وأدوار التطبيق

من مجلد المشروع في Termux:

```bash
createdb -p 5432 -U "$(id -un)" ozones_core_test
export POSTGRES_DB=ozones_core_test
export POSTGRES_ADMIN_USER="$(id -un)"
export OZONES_MIGRATOR_PASSWORD="$(openssl rand -hex 32)"
export OZONES_APP_PASSWORD="$(openssl rand -hex 32)"
bash scripts/postgres/bootstrap_roles.sh
```

احتفظ بكلمتي المرور في مكان آمن؛ لن تظهرهما السكربتات في المخرجات. لا تستخدم حساب bootstrap أو `u0_a27` داخل إعداد API. لا تعِد إنشاء الأدوار عشوائياً لقاعدة قائمة؛ شغّل السكربت مرة واحدة لكل قاعدة اختبار.

## 3. التحقق من وصول Ubuntu PRoot إلى خدمات Termux

ادخل Ubuntu ثم نفّذ: 

```bash
pg_isready -h 127.0.0.1 -p 5432
redis-cli -h 127.0.0.1 -p 6379 ping
```

يجب أن ترى `accepting connections` و`PONG`. إذا فشل الاتصال من PRoot مع نجاحه في Termux، شغّل Python/الاختبارات من Termux نفسه أو استخدم بيئة Linux حقيقية؛ لا تنقل PostgreSQL إلى PRoot.

## 4. تثبيت وتشغيل المشروع

من جذر المشروع في Ubuntu PRoot (أو Termux إذا كانت كل التبعيات مدعومة):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt -r requirements-dev.txt
```

اضبط المتغيرات التالية في جلسة الاختبار، مستخدماً القيم المحفوظة محلياً لكلمتي مرور الدورين:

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

استبدل `APP_PASSWORD` و`MIGRATOR_PASSWORD` محلياً بالقيم التي ولّدتها عند إنشاء الأدوار. لا تضعها في Git أو في الأرشيف المشترك. تأكد أن Redis DB رقم 1 مخصص للاختبار فقط؛ fixture الاختبارات ينفذ `FLUSHDB` عليه.

ثم نفّذ:

```bash
redis-cli -n 1 ping
python -m compileall -q app migrations tests scripts
PYTHONPATH=. python -m unittest discover -s tests/unit -v
bash scripts/test/run_live_tests.sh
```

يتطلب تشغيل الاختبارات الحية تثبيت المتطلبات واتصالاً حقيقياً بالخدمتين. لا تشغّل السكربت إلا بعد التأكد أن `ozones_core_test` قاعدة قابلة للتخلص وأن Redis DB 1 مخصصة للاختبارات.

## 5. حدود الهاتف

استخدم `DB_POOL_SIZE=2` و`DB_MAX_OVERFLOW=2`، ولا تشغّل Docker أو اختبارات الضغط الثقيلة على الهاتف. نتائج الهاتف لا تثبت أداء أو استقرار VPS. اختبارات SMTP حقيقية وTLS ونسخ احتياطي/استعادة يجب إكمالها على بيئة نشر فعلية.
