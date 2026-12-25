# Ozones Core API — دليل استكشاف الأخطاء وإصلاحها (Troubleshooting)

## أخطاء شائعة وحلولها
1. **فشل تفعيل RLS أو رؤية بيانات فارغة:**
   - تأكد من تمرير ترويسة `X-Organization-Id` الصالحة وأن المستخدم عضو فعلي في المؤسسة.
   - تأكد من استدعاء `apply_tenant_rls_context` قبل الاستعلامات على الجداول المحمية.
2. **خطأ `MultiFernet` أو فشل فك تشفير أسرار Webhooks:**
   - تحقق من متغير `WEBHOOK_ENCRYPTION_KEYS` في البيئة (قائمة مفاتيح Fernet مفصولة بفواصل؛ المفتاح الأول للتشفير الجديد والباقي لفك تشفير الأسرار القديمة أثناء التدوير).
3. **خطأ `email-validator` عند استيراد نماذج Pydantic:**
   - ثبّت جميع الاعتماديات عبر `pip install -r requirements.txt`.
4. **رفض تعديل أو حذف صف في `journal_entries` أو `audit_logs`:**
   - هذا سلوك أمني مقصود بواسطة مشغّلي PostgreSQL (`forbid_ledger_mutation` و`forbid_audit_mutation`). لتصحيح قيد مالي استخدم `POST /api/v1/ledger/entries/{entry_id}/reverse`.
5. **تعثر Webhook خارجي بسبب خطأ SSRF:**
   - النظام يمنع عناوين `localhost` والشبكات الخاصة (`10.0.0.0/8`, `127.0.0.0/8`, `169.254.169.254`, إلخ). استخدم عنوان HTTPS عام صالح.
