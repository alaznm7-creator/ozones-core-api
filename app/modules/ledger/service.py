"""Atomic double-entry ledger service with row-level locking, reversals, reconciliation, and idempotency."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.modules.ledger.accounting import (
    LedgerLineSpec,
    build_reversal_lines,
    compute_idempotency_fingerprint,
    compute_next_balance,
    normalize_amount,
    validate_balanced_entry,
)
from app.modules.ledger.models import IdempotencyKey, JournalEntry, LedgerAccount, LedgerLine
from app.modules.ledger.repository import LedgerRepository
from app.modules.ledger.schemas import LedgerAccountCreateRequest, ReconciliationReport


class LedgerService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = LedgerRepository(session)

    async def create_account(
        self, organization_id: UUID, payload: LedgerAccountCreateRequest
    ) -> LedgerAccount:
        existing = await self.repo.get_account_by_code(
            organization_id, payload.code.strip(), payload.currency.upper()
        )
        if existing is not None:
            raise ConflictError("Ledger account code already exists for this currency.", code="ACCOUNT_EXISTS")
        acct = LedgerAccount(
            organization_id=organization_id,
            code=payload.code.strip(),
            name=payload.name.strip(),
            account_type=payload.account_type,
            normal_side=payload.normal_side,
            currency=payload.currency.upper(),
            cached_balance=Decimal("0.000000"),
            allow_negative=payload.allow_negative,
        )
        self.session.add(acct)
        await self.session.commit()
        await self.session.refresh(acct)
        return acct

    async def post_journal_entry(
        self,
        organization_id: UUID,
        idempotency_key: str,
        reference_type: str,
        reference_id: str,
        description: str,
        lines: list[LedgerLineSpec],
        created_by_user_id: UUID | None = None,
        reverses_entry_id: UUID | None = None,
        metadata_json: dict | None = None,
        commit: bool = True,
    ) -> JournalEntry:
        """Atomically validate, check idempotency fingerprint, lock accounts in sorted order, and post.

        When ``commit=False``, caller controls transaction commit/rollback so payment confirmation,
        invoice update, subscription activation, and ledger posting execute in a single DB transaction.
        """
        validate_balanced_entry(lines)

        fingerprint = compute_idempotency_fingerprint(
            {
                "reference_type": reference_type,
                "reference_id": reference_id,
                "reverses_entry_id": str(reverses_entry_id) if reverses_entry_id else None,
                "lines": [
                    {
                        "account_id": l.account_id,
                        "direction": l.direction,
                        "amount": str(normalize_amount(l.amount)),
                        "currency": l.currency,
                    }
                    for l in lines
                ],
            }
        )

        # Check persisted idempotency key record first.
        idem_res = await self.session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.organization_id == organization_id,
                IdempotencyKey.key == idempotency_key,
            )
        )
        idem = idem_res.scalar_one_or_none()
        if idem is not None:
            if idem.request_fingerprint != fingerprint:
                raise ConflictError(
                    "Idempotency-Key was already used with a different request payload.",
                    code="IDEMPOTENCY_CONFLICT",
                )
            existing_res = await self.session.execute(
                select(JournalEntry).where(
                    JournalEntry.organization_id == organization_id,
                    JournalEntry.idempotency_key == idempotency_key,
                )
            )
            found = existing_res.scalar_one_or_none()
            if found is not None:
                return found

        # Sort account IDs deterministically before SELECT ... FOR UPDATE to prevent deadlocks.
        account_ids = sorted({UUID(line.account_id) for line in lines}, key=str)
        locked_result = await self.session.execute(
            select(LedgerAccount)
            .where(
                LedgerAccount.organization_id == organization_id,
                LedgerAccount.id.in_(account_ids),
            )
            .order_by(LedgerAccount.id)
            .with_for_update()
        )
        accounts = {acct.id: acct for acct in locked_result.scalars().all()}
        if len(accounts) != len(account_ids):
            raise NotFoundError("One or more ledger accounts do not exist in this organization.")

        entry = JournalEntry(
            organization_id=organization_id,
            idempotency_key=idempotency_key,
            reference_type=reference_type,
            reference_id=reference_id,
            description=description,
            reverses_entry_id=reverses_entry_id,
            created_by_user_id=created_by_user_id,
            metadata_json=metadata_json or {},
        )
        self.session.add(entry)
        await self.session.flush()

        for spec in lines:
            acct_id = UUID(spec.account_id)
            acct = accounts[acct_id]
            if acct.currency != spec.currency:
                raise ConflictError(
                    f"Currency mismatch for account {acct.code}: expected {acct.currency}, got {spec.currency}."
                )
            amt = normalize_amount(spec.amount)
            next_balance = compute_next_balance(
                current_balance=Decimal(str(acct.cached_balance)),
                normal_side=acct.normal_side,
                direction=spec.direction,
                amount=amt,
                allow_negative=acct.allow_negative,
            )
            acct.cached_balance = next_balance
            self.session.add(
                LedgerLine(
                    organization_id=organization_id,
                    journal_entry_id=entry.id,
                    account_id=acct.id,
                    direction=spec.direction,
                    amount=amt,
                    currency=spec.currency,
                )
            )

        self.session.add(
            IdempotencyKey(
                organization_id=organization_id,
                key=idempotency_key,
                request_fingerprint=fingerprint,
                status_code=201,
                response_body={"journal_entry_id": str(entry.id)},
                state="completed",
            )
        )

        if commit:
            await self.session.commit()
            await self.session.refresh(entry)
        else:
            await self.session.flush()
        return entry

    async def reverse_journal_entry(
        self,
        organization_id: UUID,
        original_entry_id: UUID,
        idempotency_key: str,
        reason: str,
        created_by_user_id: UUID | None = None,
    ) -> JournalEntry:
        """Create an immutable reversing journal entry swapping debit <-> credit."""
        original = await self.repo.get_entry(organization_id, original_entry_id)
        if original is None:
            raise NotFoundError("Journal entry not found.")

        orig_lines = await self.repo.get_entry_lines(organization_id, original.id)
        specs = [
            LedgerLineSpec(
                account_id=str(line.account_id),
                direction=line.direction,
                amount=Decimal(str(line.amount)),
                currency=line.currency,
            )
            for line in orig_lines
        ]
        rev_specs = build_reversal_lines(specs)
        return await self.post_journal_entry(
            organization_id=organization_id,
            idempotency_key=idempotency_key,
            reference_type="adjustment",
            reference_id=str(original.id),
            description=f"Reversal of {original.id}: {reason}",
            lines=rev_specs,
            created_by_user_id=created_by_user_id,
            reverses_entry_id=original.id,
        )

    async def reconcile_account(
        self, organization_id: UUID, account_id: UUID
    ) -> ReconciliationReport:
        acct = await self.repo.get_account(organization_id, account_id)
        if acct is None:
            raise NotFoundError("Ledger account not found.")
        lines = await self.repo.list_account_lines(organization_id, account_id)
        computed = Decimal("0.000000")
        for line in lines:
            computed = compute_next_balance(
                current_balance=computed,
                normal_side=acct.normal_side,
                direction=line.direction,
                amount=Decimal(str(line.amount)),
                allow_negative=True,
            )
        cached = Decimal(str(acct.cached_balance))
        diff = cached - computed
        return ReconciliationReport(
            account_id=acct.id,
            account_code=acct.code,
            currency=acct.currency,
            cached_balance=cached,
            computed_balance=computed,
            difference=diff,
            is_balanced=(diff == Decimal("0.000000")),
        )
