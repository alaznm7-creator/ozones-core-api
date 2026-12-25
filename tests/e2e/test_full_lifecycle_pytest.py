"""End-to-end commercial lifecycle test (requires live PostgreSQL + Redis)."""

import pytest
from httpx import AsyncClient


@pytest.mark.e2e
@pytest.mark.integration
async def test_full_tenant_lifecycle(client: AsyncClient, tenant_a_headers: dict[str, str]) -> None:
    # 1. Org analytics starts cleanly
    stats = await client.get("/api/v1/analytics/organization", headers=tenant_a_headers)
    assert stats.status_code == 200
    assert stats.json()["active_members"] >= 1

    # 2. Upload file and verify download
    upload = await client.post(
        "/api/v1/files/upload",
        headers=tenant_a_headers,
        files={"file": ("hello.txt", b"hello ozones", "text/plain")},
    )
    assert upload.status_code == 201
    file_id = upload.json()["id"]

    dl = await client.get(f"/api/v1/files/{file_id}/download", headers=tenant_a_headers)
    assert dl.status_code == 200
    assert dl.content == b"hello ozones"

    # 3. Create ledger accounts, post balanced entry, reconcile
    cash = (
        await client.post(
            "/api/v1/ledger/accounts",
            headers=tenant_a_headers,
            json={"code": "CASH", "name": "Cash", "account_type": "asset", "normal_side": "debit", "currency": "USD"},
        )
    ).json()["id"]
    rev = (
        await client.post(
            "/api/v1/ledger/accounts",
            headers=tenant_a_headers,
            json={"code": "REVENUE", "name": "Revenue", "account_type": "revenue", "normal_side": "credit", "currency": "USD"},
        )
    ).json()["id"]

    entry = await client.post(
        "/api/v1/ledger/entries",
        headers={**tenant_a_headers, "Idempotency-Key": "e2e-entry-1"},
        json={
            "reference_type": "payment",
            "reference_id": "e2e-1",
            "description": "E2E balanced entry",
            "lines": [
                {"account_id": cash, "direction": "debit", "amount": "49.00", "currency": "USD"},
                {"account_id": rev, "direction": "credit", "amount": "49.00", "currency": "USD"},
            ],
        },
    )
    assert entry.status_code == 201

    rec = await client.get(f"/api/v1/ledger/accounts/{cash}/reconcile", headers=tenant_a_headers)
    assert rec.status_code == 200
    assert rec.json()["is_balanced"] is True
