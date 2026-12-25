"""Live PostgreSQL security and billing regression tests for v1.0.6."""

import json
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.database.session import apply_tenant_rls_context
from app.modules.billing.models import Payment, PaymentWebhookEvent
from app.modules.billing.service import BillingService
from app.modules.notifications.models import EmailDeliveryLog
from app.modules.rbac.models import Permission, Role, RolePermission
from app.security.crypto import sign_webhook_payload

pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.financial]


async def test_runtime_role_is_non_owner_non_superuser_and_force_rls_is_active(
    db_session: AsyncSession,
) -> None:
    role = (
        await db_session.execute(
            text(
                """
                SELECT r.rolsuper, r.rolbypassrls,
                       r.oid = c.relowner AS is_table_owner,
                       c.relrowsecurity, c.relforcerowsecurity
                FROM pg_roles r
                JOIN pg_class c ON c.relname = 'organization_memberships'
                JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
                WHERE r.rolname = current_user
                """
            )
        )
    ).one()
    assert role.rolsuper is False
    assert role.rolbypassrls is False
    assert role.is_table_owner is False
    assert role.relrowsecurity is True
    assert role.relforcerowsecurity is True


async def test_force_rls_isolates_two_organizations_for_runtime_role(
    db_session: AsyncSession,
    tenant_a_headers: dict[str, str],
    tenant_b_headers: dict[str, str],
) -> None:
    org_a = tenant_a_headers["X-Organization-Id"]
    org_b = tenant_b_headers["X-Organization-Id"]

    await db_session.execute(
        text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
        {"tenant_id": org_a},
    )
    visible = await db_session.scalar(
        text("SELECT count(*) FROM organization_memberships WHERE organization_id = :org_b"),
        {"org_b": org_b},
    )
    assert visible == 0

    own_visible = await db_session.scalar(
        text("SELECT count(*) FROM organization_memberships WHERE organization_id = :org_a"),
        {"org_a": org_a},
    )
    assert own_visible >= 1


async def test_payment_webhook_rolls_back_when_ledger_accounts_are_missing(
    db_session: AsyncSession,
    tenant_a_headers: dict[str, str],
) -> None:
    """A verified event must not leave payment/event state committed when ledger posting fails."""
    org_id = tenant_a_headers["X-Organization-Id"]
    reference = f"v106-{uuid4().hex}"
    event_id = f"evt-{uuid4().hex}"
    raw_body = json.dumps(
        {
            "event_id": event_id,
            "event_type": "payment.succeeded",
            "provider_reference": reference,
        },
        separators=(",", ":"),
    ).encode()
    signature, _ = sign_webhook_payload("mock_webhook_secret_dev_only", raw_body)

    await apply_tenant_rls_context(db_session, UUID(org_id))
    payment = Payment(
        organization_id=UUID(org_id),
        invoice_id=None,
        provider="mock",
        provider_reference=reference,
        idempotency_key=f"idem-{uuid4().hex}",
        currency="USD",
        amount=Decimal("25.000000"),
        status="pending",
    )
    db_session.add(payment)
    await db_session.commit()

    with pytest.raises(ConflictError) as exc_info:
        await BillingService(db_session).process_payment_webhook(
            provider_name="mock",
            raw_body=raw_body,
            signature_header=signature,
            event_id=event_id,
            event_type="payment.succeeded",
            provider_reference=reference,
        )
    assert exc_info.value.code == "LEDGER_ACCOUNTS_MISSING"

    await apply_tenant_rls_context(db_session, UUID(org_id))
    persisted_payment = await db_session.scalar(
        select(Payment).where(
            Payment.organization_id == UUID(org_id),
            Payment.provider_reference == reference,
        )
    )
    assert persisted_payment is not None
    assert persisted_payment.status == "pending"

    event_count = await db_session.scalar(
        select(PaymentWebhookEvent.id).where(
            PaymentWebhookEvent.provider == "mock",
            PaymentWebhookEvent.event_id == event_id,
        )
    )
    assert event_count is None


async def test_payment_resolver_is_tightly_privileged(db_session: AsyncSession) -> None:
    result = (
        await db_session.execute(
            text(
                """
                SELECT owner.rolname AS owner_name,
                       owner.rolbypassrls,
                       owner.rolcanlogin,
                       p.prosecdef,
                       p.proconfig,
                       EXISTS (
                           SELECT 1
                           FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
                           WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE'
                       ) AS public_can_execute,
                       has_function_privilege(current_user, p.oid, 'EXECUTE') AS runtime_can_execute
                FROM pg_proc p
                JOIN pg_namespace n ON n.oid = p.pronamespace
                JOIN pg_roles owner ON owner.oid = p.proowner
                WHERE n.nspname = 'public' AND p.proname = 'resolve_payment_tenant'
                """
            )
        )
    ).one()
    assert result.owner_name == "ozones_webhook_resolver"
    assert result.rolbypassrls is True
    assert result.rolcanlogin is False
    assert result.prosecdef is True
    assert any("search_path=pg_catalog, public, pg_temp" in item for item in (result.proconfig or []))
    assert result.public_can_execute is False
    assert result.runtime_can_execute is True


async def test_roles_and_email_logs_have_operation_safe_tenant_rls(
    db_session: AsyncSession,
    migrator_db_session: AsyncSession,
    tenant_a_headers: dict[str, str],
    tenant_b_headers: dict[str, str],
) -> None:
    org_a = UUID(tenant_a_headers["X-Organization-Id"])
    org_b = UUID(tenant_b_headers["X-Organization-Id"])

    global_role = Role(
        organization_id=None,
        name=f"system-{uuid4().hex[:10]}",
        description="RLS global-role test row",
        is_system=True,
    )
    role_a = Role(
        organization_id=org_a,
        name=f"tenant-a-{uuid4().hex[:10]}",
        description="RLS tenant-role test row",
        is_system=False,
    )
    role_b = Role(
        organization_id=org_b,
        name=f"tenant-b-{uuid4().hex[:10]}",
        description="RLS tenant-role test row",
        is_system=False,
    )
    permission = Permission(
        code=f"test:rls:{uuid4().hex}",
        description="RLS role-permission test permission",
        scope="organization",
    )
    system_permission = Permission(
        code=f"test:system:{uuid4().hex}",
        description="RLS system-permission escalation test",
        scope="system",
    )
    email_a = EmailDeliveryLog(
        organization_id=org_a,
        recipient=f"a-{uuid4().hex[:8]}@ozones.test",
        subject="Tenant A RLS test",
        provider="mock",
        status="mocked",
    )
    email_b = EmailDeliveryLog(
        organization_id=org_b,
        recipient=f"b-{uuid4().hex[:8]}@ozones.test",
        subject="Tenant B RLS test",
        provider="mock",
        status="mocked",
    )
    migrator_db_session.add_all([global_role, role_a, role_b, permission, system_permission, email_a, email_b])
    await migrator_db_session.flush()
    global_link = RolePermission(role_id=global_role.id, permission_id=permission.id)
    tenant_a_link = RolePermission(role_id=role_a.id, permission_id=permission.id)
    tenant_b_link = RolePermission(role_id=role_b.id, permission_id=permission.id)
    migrator_db_session.add_all([global_link, tenant_a_link, tenant_b_link])
    await migrator_db_session.commit()

    await apply_tenant_rls_context(db_session, org_a)
    assert await db_session.get(Role, global_role.id) is not None
    assert await db_session.get(Role, role_a.id) is not None
    assert await db_session.get(Role, role_b.id) is None
    assert await db_session.get(EmailDeliveryLog, email_a.id) is not None
    assert await db_session.get(EmailDeliveryLog, email_b.id) is None
    assert await db_session.get(RolePermission, global_link.id) is not None
    assert await db_session.get(RolePermission, tenant_a_link.id) is not None
    assert await db_session.get(RolePermission, tenant_b_link.id) is None

    # The runtime may attach permissions to its own role, never to a global role.
    own_link = RolePermission(role_id=role_a.id, permission_id=permission.id)
    db_session.add(own_link)
    await db_session.flush()
    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            db_session.add(RolePermission(role_id=global_role.id, permission_id=permission.id))
            await db_session.flush()
    # A tenant role may never be linked to a system-scoped permission.
    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            db_session.add(RolePermission(role_id=role_a.id, permission_id=system_permission.id))
            await db_session.flush()
    # The canonical permission catalogue is read-only for the runtime account.
    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            await db_session.execute(
                text("UPDATE permissions SET description = 'tampered' WHERE id = :permission_id"),
                {"permission_id": permission.id},
            )

    # SELECT can see global role associations, but mutation remains tenant-only.
    delete_global_link = await db_session.execute(
        text("DELETE FROM role_permissions WHERE id = :link_id"), {"link_id": global_link.id}
    )
    assert delete_global_link.rowcount == 0

    # SELECT can see global roles, but DELETE/UPDATE must remain tenant-only.
    delete_global = await db_session.execute(
        text("DELETE FROM roles WHERE id = :role_id"), {"role_id": global_role.id}
    )
    assert delete_global.rowcount == 0
    remaining_global = await db_session.scalar(
        select(Role.id).where(Role.id == global_role.id)
    )
    assert remaining_global == global_role.id
