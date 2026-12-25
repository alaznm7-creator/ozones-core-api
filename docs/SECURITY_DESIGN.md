# Ozones Core API — تصميم الأمان (Security Design)

## الضوابط المطبقة في الكود
1. **المصادقة والرموز:** JWT قصير العمر للوصول + Refresh Tokens مخزنة كـ hashes مع كشف إعادة الاستخدام وتدوير الجلسات.
2. **عزل المستأجرين (Multi-Tenancy):** لا يُوثق بأي `org_id` من العميل دون التحقق من العضوية الفعلية، مع تفعيل RLS في PostgreSQL عبر `app.current_tenant_id`.
3. **الصلاحيات (RBAC):** فصل تام بين صلاحيات `Superadmin` (`/api/v1/admin`) وأدوار المؤسسة، ومنع تصعيد الصلاحيات عبر `assert_no_privilege_escalation`.
4. **تشفير أسرار Webhooks (`KI-009`):** تشفير فعلي باستخدام `Fernet`/`MultiFernet` (`app/security/secrets_crypto.py`) مع مفاتيح خارج قاعدة البيانات (`WEBHOOK_ENCRYPTION_KEYS`) ودعم تدوير المفاتيح والأسرار دون فقدان البيانات.
5. **الحماية من SSRF:** فحص عناوين Webhook لمنع الوصول إلى الشبكات الداخلية/الخاصة/الـ loopback/metadata endpoints (`app/modules/webhooks/ssrf.py`).
6. **سجل التدقيق غير القابل للتعديل:** حجب الأسرار عبر `redact_secrets` ومنع `UPDATE`/`DELETE` على `audit_logs` بمشغل PostgreSQL (`0004`).
7. **سلامة الملفات:** تحقق من الامتدادات والحجم والنوع، وتنزيل عبر مسارات محمية وروابط موقعة.

## التحقق الميداني المطلوب قبل الإطلاق الإنتاجي
- اختبار RLS حيّ باستخدام **دور PostgreSQL غير Superuser** (`KI-003`).
- التحقق من تقييد `discount_amount` و`tax_rate_percent` في `SubscribeRequest` العام (`KI-008`).
- مراجعة إعدادات TLS/HTTPS وHeaders الأمان في Nginx وجدار الحماية على VPS.
