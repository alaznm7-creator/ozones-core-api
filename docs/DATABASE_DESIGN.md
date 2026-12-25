# Ozones Core API — تصميم قاعدة البيانات (Database Design)

## المبادئ الأساسية
- المحرك المستهدف: **PostgreSQL 16+** مع SQLAlchemy 2.x Async وAlembic.
- عزل المستأجرين: تفعيل **Row-Level Security (RLS)** على الجداول المرتبطة بالمؤسسات عبر متغير الجلسة `app.current_tenant_id`، باستخدام `apply_tenant_rls_context`.
- الدقة المالية: استخدام **`NUMERIC(20, 6)`** حصراً لجميع المبالغ، ومنع `FLOAT`/`REAL` تماماً.
- عدم قابلية التعديل (Immutability):
  - قيود الدفتر المالي محمية بمُشغّل `forbid_ledger_mutation` (التصحيح يتم عبر Reversal Entries).
  - سجلات التدقيق محمية بمُشغّل `forbid_audit_mutation`.

## سلسلة الهجرات (Alembic Linear Chain)
1. `0001_phase3_identity` (`down_revision=None`): المستخدمون، الجلسات، الرموز، المؤسسات، العضويات، الفرق، الدعوات، الأدوار والصلاحيات (مع RLS).
2. `0002_phase4_financial` (`down_revision=0001_phase3_identity`): الخطط، الاشتراكات، الفواتير، المدفوعات، حسابات الدفتر، القيود وبنود القيود (`NUMERIC(20,6)` + `CHECK`/`UNIQUE` + `forbid_ledger_mutation` + RLS).
3. `0003_phase5_platform` (`down_revision=0002_phase4_financial`): الملفات، الإشعارات وتفضيلاتها، مفاتيح API، نقاط نهاية وتسليمات Webhooks، ودالة `resolve_payment_tenant(text)` بصلاحية `SECURITY DEFINER` لمعالجة `KI-006`.
4. `0004_phase6_audit` (`down_revision=0003_phase5_platform`): جدول `audit_logs` مع RLS ومُشغّل `forbid_audit_mutation` لمنع `UPDATE`/`DELETE`.

راجع `docs/ERD.md` لمخطط العلاقات الكامل.
