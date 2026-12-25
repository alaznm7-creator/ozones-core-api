"""Pytest security, RLS, immutability trigger, SSRF, and API key tests (live PostgreSQL required)."""

from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import apply_platform_admin_rls_context, apply_tenant_rls_context
from app.modules.audit.router import AuditService
from app.modules.platform.models import AuditLog


@pytest.mark.security
@pytest.mark.integration
async def test_webhook_ssrf_rejected(client: AsyncClient, tenant_a_headers: dict[str, str]) -> None:
    resp = await client.post(
        "/api/v1/webhooks/endpoints",
        headers=tenant_a_headers,
        json={"url": "https://169.254.169.254/latest/meta-data/", "events": ["payment.succeeded"]},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "SSRF_BLOCKED"


@pytest.mark.security
@pytest.mark.integration
async def test_api_key_secret_shown_once_only(client: AsyncClient, tenant_a_headers: dict[str, str]) -> None:
    created = await client.post(
        "/api/v1/api-keys",
        headers=tenant_a_headers,
        json={"name": "CI Integration", "scopes": ["files:read"]},
    )
    assert created.status_code == 201
    raw_key = created.json()["raw_key"]
    assert raw_key.startswith("oz_live_")

    listed = await client.get("/api/v1/api-keys", headers=tenant_a_headers)
    assert listed.status_code == 200
    assert raw_key not in str(listed.json())


@pytest.mark.security
@pytest.mark.integration
async def test_non_superadmin_blocked_from_admin_api(
    client: AsyncClient, tenant_a_headers: dict[str, str]
) -> None:
    resp = await client.get("/api/v1/admin/overview", headers=tenant_a_headers)
    assert resp.status_code == 403


@pytest.mark.security
@pytest.mark.integration
async def test_runtime_can_insert_tenant_audit_log(
    db_session: AsyncSession,
    tenant_a_headers: dict[str, str],
    tenant_b_headers: dict[str, str],
) -> None:
    """The normal non-owner app role can append audit rows only for its current tenant."""
    organization_id = UUID(tenant_a_headers["X-Organization-Id"])
    await apply_tenant_rls_context(db_session, organization_id)
    action = f"test.audit.insert.{uuid4().hex}"
    entry = await AuditService(db_session).record(
        action=action,
        resource_type="test",
        organization_id=organization_id,
        metadata={"token": "must-be-redacted"},
    )
    await db_session.commit()

    await apply_tenant_rls_context(db_session, organization_id)
    persisted = await db_session.get(AuditLog, entry.id)
    assert persisted is not None
    assert persisted.organization_id == organization_id
    assert persisted.action == action
    assert "must-be-redacted" not in str(persisted.metadata_json)

    # Tenant A must not append a row attributed to Tenant B.
    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            db_session.add(
                AuditLog(
                    organization_id=UUID(tenant_b_headers["X-Organization-Id"]),
                    actor_user_id=None,
                    action=f"test.audit.cross-tenant.{uuid4().hex}",
                    resource_type="test",
                    outcome="success",
                )
            )
            await db_session.flush()


@pytest.mark.security
@pytest.mark.integration
async def test_platform_admin_rls_context_can_read_cross_tenant_rows(
    db_session: AsyncSession,
    tenant_b_headers: dict[str, str],
) -> None:
    """The platform-admin GUC opens cross-tenant visibility only in this transaction."""
    organization_id = UUID(tenant_b_headers["X-Organization-Id"])
    await apply_platform_admin_rls_context(db_session)
    count = await db_session.scalar(
        text("SELECT count(*) FROM organization_memberships WHERE organization_id = :org_id"),
        {"org_id": organization_id},
    )
    assert count >= 1


@pytest.mark.security
@pytest.mark.integration
async def test_platform_admin_can_append_system_audit_log(db_session: AsyncSession) -> None:
    """System-wide NULL-tenant audit entries require the platform-admin RLS context."""
    await apply_platform_admin_rls_context(db_session)
    entry = await AuditService(db_session).record(
        action=f"test.platform.audit.{uuid4().hex}",
        resource_type="test",
        organization_id=None,
        metadata={"source": "platform-admin-test"},
    )
    await db_session.commit()
    assert entry.id is not None
    # The superadmin marker is transaction-local and must not survive commit.
    current_marker = await db_session.scalar(
        text("SELECT current_setting('app.is_platform_admin', true)")
    )
    assert current_marker in (None, "")


@pytest.mark.security
@pytest.mark.integration
async def test_audit_log_immutability_trigger(
    migrator_db_session: AsyncSession, tenant_a_headers: dict[str, str]
) -> None:
    """Confirm PostgreSQL trigger blocks deleting an actual tenant audit row."""
    organization_id = UUID(tenant_a_headers["X-Organization-Id"])
    row = AuditLog(
        organization_id=organization_id,
        actor_user_id=None,
        action=f"test.immutable.{uuid4().hex}",
        resource_type="test",
        resource_id="immutability-check",
        outcome="success",
    )
    migrator_db_session.add(row)
    await migrator_db_session.commit()
    with pytest.raises(DBAPIError):
        await migrator_db_session.execute(
            text("DELETE FROM audit_logs WHERE id = :row_id"), {"row_id": row.id}
        )
        await migrator_db_session.flush()
    await migrator_db_session.rollback()


@pytest.mark.security
@pytest.mark.integration
async def test_rls_blocks_cross_tenant_raw_query(
    db_session: AsyncSession,
    tenant_a_headers: dict[str, str],
    tenant_b_headers: dict[str, str],
) -> None:
    """Requires non-superuser DB role. Under tenant A context, zero tenant B rows may be visible."""
    org_a = tenant_a_headers["X-Organization-Id"]
    org_b = tenant_b_headers["X-Organization-Id"]
    await db_session.execute(
        text("SELECT set_config('app.current_tenant_id', :tid, true)"),
        {"tid": org_a},
    )
    res = await db_session.execute(
        text("SELECT count(*) FROM organization_memberships WHERE organization_id = :b"),
        {"b": org_b},
    )
    assert res.scalar_one() == 0
