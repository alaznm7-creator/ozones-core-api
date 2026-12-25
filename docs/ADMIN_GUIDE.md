# Ozones Core API — دليل الإدارة (Admin Guide)

## فصل الصلاحيات
- **Superadmin (مستوى المنصة):** الوصول إلى `/api/v1/admin/*` لإدارة المستخدمين والمؤسسات والاشتراكات والفواتير والمدفوعات ومراجعة سجل التدقيق الشامل وتعليق الحسابات أو المؤسسات.
- **Organization Admin (مستوى المؤسسة):** محصور داخل مؤسسته عبر `X-Organization-Id` وRLS، ويدير أعضاءه وفرقه ودعواته وأدواره وإعدادات Webhooks ومفاتيح API وعرض تحليلات مؤسسته فقط (`/api/v1/analytics/organization`).

## تهيئة بيانات تجريبية آمنة
```bash
python3 scripts/seed_demo.py
```
لا تشغّل بيانات العرض التجريبي في بيئة الإنتاج الفعلية. استخدم بيانات اعتماد قوية ومتغيرات بيئة آمنة خارج المستودع.

## إجراءات التعليق والاستجابة للحوادث
- تعليق مستخدم: `POST /api/v1/admin/users/{user_id}/suspend`
- تعليق مؤسسة: `POST /api/v1/admin/organizations/{org_id}/suspend`
- مراجعة الأثر: `GET /api/v1/admin/audit-logs`
