# Ozones Core API v1.0.6 — تقرير منع التراجعات

## الإصلاحات المحمية باختبارات أو فحوص

| المجال | حماية التراجع | نتيجة الفحص الحالي |
|---|---|---|
| إصدار المشروع | اختبار يطابق نسخة التطبيق مع الإصدار `1.0.6` | ناجح ضمن unit suite |
| صلاحيات الدور | اختبارات ثابتة تتحقق من سمات runtime role وعضوياته المميزة | ناجح ضمن unit suite؛ يتبقى اختبار PostgreSQL حي |
| دور migrator/resolver | شروط Fail-Closed داخل الهجرة | SQL Offline متولد؛ لم يطبق على PostgreSQL حي |
| `permissions` catalog | منع INSERT/UPDATE/DELETE لحساب التطبيق | تحقق static؛ يتبقى اختبار صلاحيات PostgreSQL حي |
| `roles` | سياسات قراءة النظام وكتابة tenant-only | اختبار pytest حي مضاف؛ لم يشغّل بعد |
| `role_permissions` | سياسات RLS موروثة من الدور، ومنع system-scope للمؤسسة | اختبارات pytest حية مضافة؛ لم تشغّل بعد |
| `audit_logs` | إدراج tenant-only أو platform-admin؛ immutable trigger باقٍ | اختبارات pytest حية مضافة؛ لم تشغّل بعد |
| Platform admin RLS | GUC transaction-local بعد `require_superadmin` | static check ناجح؛ اختبار PostgreSQL حي مضاف |
| Payment webhook rollback | التراجع عند غياب حسابات Ledger | اختبار pytest حي موجود؛ لم يشغّل بعد |
| Redis/ARQ وOutbox | اختبارات وحدة behavioral من الإصدارات السابقة | جزء الوحدة ناجح؛ التنفيذ الحي متبقٍ |
| Psycopg 3 | requirements/settings/migrations موحدة | فحص static وتوليد SQL ناجح؛ الاتصال الحي متبقٍ |

## تغييرات سلوكية مهمة

1. حساب التطبيق لا يجب أن يكون Superuser أو مالك كائنات أو عضواً في دور يملك `BYPASSRLS`.
2. لا يستطيع حساب التطبيق تغيير كتالوج الصلاحيات العامة.
3. لا يستطيع عضو مؤسسة ربط دورها بصلاحية ذات `scope='system'` عبر SQL مباشرة.
4. يمكن للخدمات إضافة سجلات تدقيق للمؤسسة الحالية؛ ولا يسمح بسجل نظامي عام إلا بعد تحقق صلاحية platform-superadmin.
5. تستطيع واجهات platform-superadmin استعراض البيانات عبر المؤسسات بعد التحقق، دون جعل حساب التطبيق نفسه `BYPASSRLS`.
6. لا يملك مستأجر عادي تعديل أو حذف أدوار النظام أو associations التابعة لها.

## ما بقي مفتوحاً

- تشغيل pytest integration/security/e2e ضد PostgreSQL وRedis الحقيقيين.
- إثبات صلاحيات الأدوار وRLS والدالة `SECURITY DEFINER` بعد تطبيق migration `0009`.
- اختبار CI كامل أو بيئة staging، ثم SMTP وHTTPS وDocker/TLS والنسخ الاحتياطي/الاستعادة.

**الحكم:** لا توجد تراجعات في اختبارات الوحدة أو توليد SQL Offline. الاعتماد التشغيلي والأمني النهائي ينتظر نتائج الاختبارات الحية.
