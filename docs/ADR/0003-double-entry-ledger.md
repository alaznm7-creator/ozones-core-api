# ADR-0003: Double-Entry Financial Ledger

## Status
Accepted

## Context
Simple `wallet.balance += amount` columns lose auditability, allow silent drift, and are vulnerable to race conditions and duplicate requests.

## Decision
Implement an **immutable Double-Entry Ledger**:
- All amounts use `NUMERIC(20, 6)` in PostgreSQL and `Decimal` in Python (never `float`).
- Every financial event posts a `journal_entry` with at least two `ledger_lines` where `SUM(debit) == SUM(credit)` per currency.
- Posted journal entries and lines are immutable; corrections require a new reversing journal entry linked via `reverses_entry_id`.
- Cached account balances (`ledger_accounts.cached_balance`) are updated only inside the same DB transaction under `SELECT ... FOR UPDATE` locks sorted by `account_id` to prevent deadlocks.
- Mutations require an `Idempotency-Key` enforced by a unique constraint `(organization_id, idempotency_key)`.

## Consequences
- Positive: Full accounting integrity, atomic reconciliation, replay/duplicate safety.
- Negative: Slightly higher write overhead and stricter schema rules compared to single-column balance mutations.
