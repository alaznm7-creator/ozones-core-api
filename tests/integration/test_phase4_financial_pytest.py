"""Pytest integration & concurrency suite for Phase 4 (requires live PostgreSQL + Redis + CI)."""

import asyncio

import pytest
from httpx import AsyncClient


@pytest.mark.integration
@pytest.mark.financial
async def test_idempotency_key_prevents_double_post(client: AsyncClient, tenant_a_headers: dict) -> None:
    """Submitting identical journal entry twice with same Idempotency-Key returns same entry ID."""
    acct_a = (
        await client.post(
            "/api/v1/ledger/accounts",
            headers=tenant_a_headers,
            json={"code": "CASH", "name": "Cash", "account_type": "asset", "normal_side": "debit", "currency": "USD"},
        )
    ).json()["id"]
    acct_b = (
        await client.post(
            "/api/v1/ledger/accounts",
            headers=tenant_a_headers,
            json={"code": "REV", "name": "Revenue", "account_type": "revenue", "normal_side": "credit", "currency": "USD"},
        )
    ).json()["id"]

    payload = {
        "reference_type": "payment",
        "reference_id": "inv_123",
        "description": "Test payment",
        "lines": [
            {"account_id": acct_a, "direction": "debit", "amount": "100.00", "currency": "USD"},
            {"account_id": acct_b, "direction": "credit", "amount": "100.00", "currency": "USD"},
        ],
    }
    headers = {**tenant_a_headers, "Idempotency-Key": "idem-pay-123"}
    r1 = await client.post("/api/v1/ledger/entries", headers=headers, json=payload)
    r2 = await client.post("/api/v1/ledger/entries", headers=headers, json=payload)
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]


@pytest.mark.integration
@pytest.mark.concurrency
@pytest.mark.financial
async def test_concurrent_debits_postgres_row_lock(client: AsyncClient, tenant_a_headers: dict) -> None:
    """With balance 100.00, firing 5 simultaneous debits of 60.00 must allow exactly 1."""
    wallet = (
        await client.post(
            "/api/v1/ledger/accounts",
            headers=tenant_a_headers,
            json={"code": "WALLET", "name": "Wallet", "account_type": "liability", "normal_side": "credit", "currency": "USD"},
        )
    ).json()["id"]
    cash = (
        await client.post(
            "/api/v1/ledger/accounts",
            headers=tenant_a_headers,
            json={"code": "CLEARING", "name": "Clearing", "account_type": "asset", "normal_side": "debit", "currency": "USD"},
        )
    ).json()["id"]

    await client.post(
        "/api/v1/ledger/entries",
        headers={**tenant_a_headers, "Idempotency-Key": "seed-100"},
        json={
            "reference_type": "adjustment",
            "reference_id": "seed",
            "description": "Seed wallet",
            "lines": [
                {"account_id": cash, "direction": "debit", "amount": "100.00", "currency": "USD"},
                {"account_id": wallet, "direction": "credit", "amount": "100.00", "currency": "USD"},
            ],
        },
    )

    async def try_debit(i: int):
        return await client.post(
            "/api/v1/ledger/entries",
            headers={**tenant_a_headers, "Idempotency-Key": f"debit-{i}"},
            json={
                "reference_type": "transfer",
                "reference_id": f"tx-{i}",
                "description": "Concurrent debit",
                "lines": [
                    {"account_id": wallet, "direction": "debit", "amount": "60.00", "currency": "USD"},
                    {"account_id": cash, "direction": "credit", "amount": "60.00", "currency": "USD"},
                ],
            },
        )

    responses = await asyncio.gather(*[try_debit(i) for i in range(5)])
    statuses = [r.status_code for r in responses]
    assert statuses.count(201) == 1
    assert statuses.count(422) == 4
