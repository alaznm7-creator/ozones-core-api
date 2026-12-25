# Ozones Core API — دليل الصيانة والتشغيل (Maintenance Guide)

## المهام الدورية الموصى بها
- **يومياً:** التحقق من `/health/ready` ومقاييس `/metrics` وسجلات ARQ Worker وتشغيل النسخ الاحتياطي لقاعدة البيانات والملفات (`scripts/backup_postgres.sh`, `scripts/backup_files.sh`).
- **أسبوعياً:** مراجعة `audit_logs` وتسليمات Webhooks الفاشلة وتحديثات الأمان لنظام Ubuntu والحاويات.
- **شهرياً:** اختبار استعادة نسخة احتياطية كاملة في بيئة معزولة باستخدام `scripts/restore_postgres.sh` و`scripts/restore_files.sh`.
- **دورياً (تدوير الأسرار):**
  1. أضف مفتاح Fernet جديداً في بداية `WEBHOOK_ENCRYPTION_KEYS`.
  2. أعد تشغيل الخدمة.
  3. دوّر أسرار نقاط النهاية عبر `POST /api/v1/webhooks/endpoints/{endpoint_id}/rotate-secret`.
  4. أزل المفتاح القديم بعد التأكد من إعادة تشفير جميع السجلات.

## التحديث والهجرات (Alembic)
```bash
alembic current
alembic upgrade head
```
احرص دائماً على أخذ نسخة احتياطية قبل تشغيل `alembic upgrade head` في الإنتاج.
