"""Repository layer for Double-Entry Ledger strictly scoped by organization_id."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ledger.models import JournalEntry, LedgerAccount, LedgerLine


class LedgerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_accounts(self, organization_id: UUID) -> list[LedgerAccount]:
        res = await self.session.execute(
            select(LedgerAccount)
            .where(LedgerAccount.organization_id == organization_id)
            .order_by(LedgerAccount.code, LedgerAccount.currency)
        )
        return list(res.scalars().all())

    async def get_account(self, organization_id: UUID, account_id: UUID) -> LedgerAccount | None:
        res = await self.session.execute(
            select(LedgerAccount).where(
                LedgerAccount.organization_id == organization_id,
                LedgerAccount.id == account_id,
            )
        )
        return res.scalar_one_or_none()

    async def get_account_by_code(
        self, organization_id: UUID, code: str, currency: str
    ) -> LedgerAccount | None:
        res = await self.session.execute(
            select(LedgerAccount).where(
                LedgerAccount.organization_id == organization_id,
                LedgerAccount.code == code,
                LedgerAccount.currency == currency,
            )
        )
        return res.scalar_one_or_none()

    async def get_entry(self, organization_id: UUID, entry_id: UUID) -> JournalEntry | None:
        res = await self.session.execute(
            select(JournalEntry).where(
                JournalEntry.organization_id == organization_id,
                JournalEntry.id == entry_id,
            )
        )
        return res.scalar_one_or_none()

    async def list_entries(self, organization_id: UUID, limit: int = 50) -> list[JournalEntry]:
        res = await self.session.execute(
            select(JournalEntry)
            .where(JournalEntry.organization_id == organization_id)
            .order_by(JournalEntry.created_at.desc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def get_entry_lines(self, organization_id: UUID, entry_id: UUID) -> list[LedgerLine]:
        res = await self.session.execute(
            select(LedgerLine).where(
                LedgerLine.organization_id == organization_id,
                LedgerLine.journal_entry_id == entry_id,
            )
        )
        return list(res.scalars().all())

    async def list_account_lines(self, organization_id: UUID, account_id: UUID) -> list[LedgerLine]:
        res = await self.session.execute(
            select(LedgerLine).where(
                LedgerLine.organization_id == organization_id,
                LedgerLine.account_id == account_id,
            )
        )
        return list(res.scalars().all())
