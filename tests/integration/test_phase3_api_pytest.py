"""Pytest integration & tenant-isolation tests for Phase 3.

NOTE: Requires live PostgreSQL + Redis + SQLAlchemy + PyJWT + Argon2.
Run in Docker or CI via:
    alembic upgrade head && pytest tests/integration/test_phase3_api_pytest.py
"""

from uuid import uuid4

import pytest
from httpx import AsyncClient


@pytest.mark.integration
@pytest.mark.security
async def test_cross_tenant_isolation_denied(client: AsyncClient) -> None:
    """User A belonging to Tenant A must receive 403 when spoofing Tenant B's X-Organization-Id."""
    # 1. Register & log in unique users so the disposable DB may be reused.
    suffix = uuid4().hex[:12]
    email_a = f"alice_{suffix}@tenanta.test"
    email_b = f"bob_{suffix}@tenantb.test"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email_a, "password": "StrongPassword123!", "full_name": "Alice A"},
    )
    await client.post(
        "/api/v1/auth/register",
        json={"email": email_b, "password": "StrongPassword123!", "full_name": "Bob B"},
    )
    tok_a = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": email_a, "password": "StrongPassword123!"},
        )
    ).json()["access_token"]
    tok_b = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": email_b, "password": "StrongPassword123!"},
        )
    ).json()["access_token"]

    # 2. Create Org A and Org B
    org_a = (
        await client.post(
            "/api/v1/organizations",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"name": f"Tenant A {suffix}", "slug": f"tenant-a-{suffix}"},
        )
    ).json()["id"]
    org_b = (
        await client.post(
            "/api/v1/organizations",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"name": f"Tenant B {suffix}", "slug": f"tenant-b-{suffix}"},
        )
    ).json()["id"]
    assert org_a != org_b

    # 3. User A attempts to access Tenant B's organization, members, teams, and roles
    for path in (
        "/api/v1/organizations/current",
        "/api/v1/organizations/current/members",
        "/api/v1/organizations/current/teams",
        "/api/v1/rbac/roles",
    ):
        resp = await client.get(
            path,
            headers={"Authorization": f"Bearer {tok_a}", "X-Organization-Id": org_b},
        )
        assert resp.status_code == 403, f"Cross-tenant leak detected on {path}: {resp.status_code}"


@pytest.mark.integration
@pytest.mark.security
async def test_refresh_token_reuse_revokes_session(client: AsyncClient) -> None:
    email = f"reuse_{uuid4().hex[:12]}@test.dev"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Reuse User"},
    )
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    first_refresh = login_resp.json()["refresh_token"]

    rotate_resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
    assert rotate_resp.status_code == 200
    assert rotate_resp.json()["refresh_token"] != first_refresh

    # Reusing the old refresh token after grace window must return 401 and revoke session.
    reuse_resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
    assert reuse_resp.status_code == 401
