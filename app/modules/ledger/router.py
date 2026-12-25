"""FastAPI router for Double-Entry Financial Ledger."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.ledger.accounting import LedgerLineSpec
from app.modules.ledger.repository import LedgerRepository
from app.modules.ledger.schemas import (
    JournalEntryCreateRequest,
    JournalEntryOut,
    LedgerAccountCreateRequest,
    LedgerAccountOut,
    LedgerLineOut,
    ReconciliationReport,
    ReversalEntryRequest,
)
from app.modules.ledger.service import LedgerService

router = APIRouter(prefix="/ledger", tags=["Financial Ledger"])


@router.get("/accounts", response_model=list[LedgerAccountOut])
async def list_accounts(
    ctx: TenantContext = Depends(require_permission("ledger:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[LedgerAccountOut]:
    accounts = await LedgerRepository(session).list_accounts(ctx.organization_id)
    return [LedgerAccountOut.model_validate(a) for a in accounts]


@router.post("/accounts", response_model=LedgerAccountOut, status_code=status.HTTP_201_CREATED)
async def create_account(
    payload: LedgerAccountCreateRequest,
    ctx: TenantContext = Depends(require_permission("ledger:write")),
    session: AsyncSession = Depends(get_db_session),
) -> LedgerAccountOut:
    acct = await LedgerService(session).create_account(ctx.organization_id, payload)
    return LedgerAccountOut.model_validate(acct)


@router.get("/accounts/{account_id}/reconcile", response_model=ReconciliationReport)
async def reconcile_account(
    account_id: UUID,
    ctx: TenantContext = Depends(require_permission("ledger:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ReconciliationReport:
    return await LedgerService(session).reconcile_account(ctx.organization_id, account_id)


@router.get("/entries", response_model=list[JournalEntryOut])
async def list_entries(
    ctx: TenantContext = Depends(require_permission("ledger:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[JournalEntryOut]:
    repo = LedgerRepository(session)
    entries = await repo.list_entries(ctx.organization_id)
    out: list[JournalEntryOut] = []
    for entry in entries:
        lines = await repo.get_entry_lines(ctx.organization_id, entry.id)
        out.append(
            JournalEntryOut(
                id=entry.id,
                organization_id=entry.organization_id,
                idempotency_key=entry.idempotency_key,
                reference_type=entry.reference_type,
                reference_id=entry.reference_id,
                description=entry.description,
                reverses_entry_id=entry.reverses_entry_id,
                created_by_user_id=entry.created_by_user_id,
                created_at=entry.created_at,
                lines=[LedgerLineOut.model_validate(l) for l in lines],
            )
        )
    return out


@router.post("/entries", response_model=JournalEntryOut, status_code=status.HTTP_201_CREATED)
async def post_entry(
    payload: JournalEntryCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: TenantContext = Depends(require_permission("ledger:write")),
    session: AsyncSession = Depends(get_db_session),
) -> JournalEntryOut:
    if not idempotency_key:
        raise BadRequestError("Idempotency-Key header is required for financial mutations.", code="IDEMPOTENCY_KEY_REQUIRED")
    specs = [
        LedgerLineSpec(
            account_id=str(line.account_id),
            direction=line.direction,
            amount=line.amount,
            currency=line.currency.upper(),
        )
        for line in payload.lines
    ]
    entry = await LedgerService(session).post_journal_entry(
        organization_id=ctx.organization_id,
        idempotency_key=idempotency_key,
        reference_type=payload.reference_type,
        reference_id=payload.reference_id,
        description=payload.description,
        lines=specs,
        created_by_user_id=ctx.user_id,
        metadata_json=payload.metadata_json,
    )
    lines = await LedgerRepository(session).get_entry_lines(ctx.organization_id, entry.id)
    return JournalEntryOut(
        id=entry.id,
        organization_id=entry.organization_id,
        idempotency_key=entry.idempotency_key,
        reference_type=entry.reference_type,
        reference_id=entry.reference_id,
        description=entry.description,
        reverses_entry_id=entry.reverses_entry_id,
        created_by_user_id=entry.created_by_user_id,
        created_at=entry.created_at,
        lines=[LedgerLineOut.model_validate(l) for l in lines],
    )


@router.post("/entries/{entry_id}/reverse", response_model=JournalEntryOut, status_code=status.HTTP_201_CREATED)
async def reverse_entry(
    entry_id: UUID,
    payload: ReversalEntryRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: TenantContext = Depends(require_permission("ledger:write")),
    session: AsyncSession = Depends(get_db_session),
) -> JournalEntryOut:
    if not idempotency_key:
        raise BadRequestError("Idempotency-Key header is required for reversal entries.", code="IDEMPOTENCY_KEY_REQUIRED")
    entry = await LedgerService(session).reverse_journal_entry(
        organization_id=ctx.organization_id,
        original_entry_id=entry_id,
        idempotency_key=idempotency_key,
        reason=payload.reason,
        created_by_user_id=ctx.user_id,
    )
    lines = await LedgerRepository(session).get_entry_lines(ctx.organization_id, entry.id)
    if not lines:
        raise NotFoundError("Reversed journal entry lines not found.")
    return JournalEntryOut(
        id=entry.id,
        organization_id=entry.organization_id,
        idempotency_key=entry.idempotency_key,
        reference_type=entry.reference_type,
        reference_id=entry.reference_id,
        description=entry.description,
        reverses_entry_id=entry.reverses_entry_id,
        created_by_user_id=entry.created_by_user_id,
        created_at=entry.created_at,
        lines=[LedgerLineOut.model_validate(l) for l in lines],
    )
