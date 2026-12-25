# Ozones Core API v1.0.6 — تقرير الإصلاحات

تاريخ العمل: 25 كانون الأول 2026  
النسخة المصدرية: `ozones-core-api-v1.0.5-FULL.zip`  
النسخة الناتجة: `ozones-core-api-v1.0.6-FULL.zip`

## 1. فصل صلاحيات PostgreSQL

- فصل حسابات bootstrap وmigration وruntime وpayment resolver.
- جعل `ozones_app` حساب `LOGIN` محدوداً: `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOBYPASSRLS`, و`NOINHERIT`.
- منع عضوية حساب التطبيق المباشرة أو غير المباشرة في أي دور `SUPERUSER` أو `BYPASSRLS`.
- جعل `ozones_migrator` مسؤولاً عن مخطط `public` وكائنات التطبيق، مع بقائه غير Superuser.
- إبقاء ملكية قاعدة البيانات لدى حساب bootstrap الإداري؛ لا ينقل سكربت bootstrap ملكية قاعدة البيانات.
- نقل ملكية الجداول/العروض/التسلسلات القديمة ودوال المشروع المحددة إلى دور الترحيلات عند ترقية قاعدة قديمة.
- سحب صلاحيات الكتابة من حساب التطبيق على `permissions` ومنحه `SELECT` فقط.

## 2. RLS وعزل المؤسسات

- إضافة سياسات `roles` التي تسمح بقراءة الأدوار العامة، مع منع المستأجر من تعديلها أو حذفها.
- تفعيل `ENABLE` و`FORCE ROW LEVEL SECURITY` على `role_permissions` وربط عزلها بالمؤسسة المالكة للدور.
- منع حساب التطبيق من إضافة أو تعديل association يربط دور مؤسسة بصلاحية ذات `scope='system'`، وتنظيف أي associations قديمة من هذا النوع أثناء الترقية.
- إبقاء صلاحيات associations للأدوار العامة للقراءة فقط من حساب المؤسسة؛ إدارتها تتم بدور موثوق.
- إضافة سياسة INSERT لسجلات `audit_logs` تسمح فقط بسجل للمؤسسة الحالية، أو من سياق platform-superadmin الموثق.
- إضافة سياسات platform-admin على الجداول متعددة المستأجرين. يتم تفعيل `app.is_platform_admin` محلياً للمعاملة بعد نجاح `require_superadmin`، وليس من مدخل يرسله العميل.
- دعم قراءة سجلات التدقيق العامة وإضافتها لمسارات platform-superadmin، مع بقاء سجلات التدقيق غير قابلة للتعديل أو الحذف بواسطة trigger.
- الحفاظ على سياسات tenant العادية؛ سياسة platform-admin مضافة كمسار منفصل.

## 3. دالة payment tenant resolver

- إعادة إنشاء `resolve_payment_tenant(text)` بصيغة `SECURITY DEFINER`.
- تثبيت `search_path` وتسمية الجدول/الأعمدة صراحةً.
- نقل ملكية الدالة إلى `ozones_webhook_resolver` وهو دور `NOLOGIN` و`NOSUPERUSER` و`BYPASSRLS`.
- منح هذا الدور قراءة العمودين المطلوبين فقط من `payments`.
- إزالة `EXECUTE` عن `PUBLIC` ومنحه لحساب التطبيق فقط.
- اشتراط أدوار قاعدة البيانات الصحيحة قبل تطبيق الهجرة، ورفض ترقية قاعدة لا تستخدم `ozones_migrator`.

## 4. إعداد الاختبارات والاعتماديات

- اعتماد Psycopg 3 لكل من SQLAlchemy async واتصال Alembic sync؛ إزالة الحاجة إلى `asyncpg` منفصل.
- توسيع قيد `argon2-cffi` لتضمين إصدار يدعم إصدارات Python الحديثة المستخدمة في الاختبار.
- جعل `TEST_DATABASE_URL` و`TEST_REDIS_URL` مصدرَي إعداد الاختبارات الحية، مع Redis DB مخصص للاختبارات.
- استخدام جلسة قاعدة بيانات منفصلة لكل طلب في HTTP test client.
- إضافة اختبارات PostgreSQL حية لعزل المؤسسات، وصلاحيات الدور، وربط الصلاحيات، والكتالوج، وإضافة سجل التدقيق، ووصول platform-admin، وrollback الدفع.
- استبدال اختبارات `NotImplementedError` السابقة باختبارات فعلية تعتمد خدمة PostgreSQL.

## 5. التشغيل والوثائق

- إضافة دليل اختبار خاص بـ Termux يستخدم خدمتي PostgreSQL وRedis الأصليتين خارج PRoot.
- إضافة `.gitignore` لحماية ملفات البيئة والأسرار وملفات Python المؤقتة.
- تصحيح إعداد Nginx ليكون TLS profile اختيارياً حتى وجود شهادة صحيحة.
- توحيد الترخيص إلى Apache License 2.0 مع `NOTICE` و`COPYRIGHT.md` و`TRADEMARKS.md`.

## 6. الملفات الأهم

- `migrations/versions/0009_v106_runtime_roles_and_rls.py`
- `scripts/postgres/bootstrap_roles.sh`
- `scripts/postgres/init/10-create-roles.sh`
- `app/database/session.py`
- `app/api/deps.py`
- `tests/security/test_v101_rls_and_billing_pytest.py`
- `tests/security/test_security_and_rls_pytest.py`
- `tests/unit/test_v106_hardening.py`
- `docs/TERMUX_NATIVE_TESTING.md`

## حدود هذا التقرير

هذا التقرير يصف تغييرات الكود والإعدادات التي أضيفت إلى الأرشيف. لا يعني نجاح الاختبارات الحية على PostgreSQL/Redis أو اعتماد النسخة للإنتاج؛ نتائج البيئة والفحوص المتاحة موثقة في `TEST_REPORT_v1.0.6.md`.
