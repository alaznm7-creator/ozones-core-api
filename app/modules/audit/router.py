"""Audit logging service and strictly read-only REST router (no update/delete endpoints)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.core.logging import redact_secrets
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.platform.models import AuditLog


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID | None
    actor_user_id: UUID | None
    action: str
    resource_type: str
    resource_id: str | None
    outcome: str
    ip_address: str | None
    user_agent: str | None
    metadata_json: dict
    created_at: datetime


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(
        self,
        action: str,
        resource_type: str,
        outcome: str = "success",
        organization_id: UUID | None = None,
        actor_user_id: UUID | None = None,
        resource_id: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        metadata: dict | None = None,
    ) -> AuditLog:
        """Persist an immutable audit entry with recursive secret redaction."""
        safe_meta = redact_secrets(metadata or {})
        entry = AuditLog(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            ip_address=ip_address,
            user_agent=user_agent,
            metadata_json=safe_meta if isinstance(safe_meta, dict) else {},
        )
        self.session.add(entry)
        await self.session.flush()
        return entry


router = APIRouter(prefix="/audit-logs", tags=["Audit Logs"])


@router.get("", response_model=list[AuditLogOut])
async def list_org_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    action: str | None = Query(default=None),
    ctx: TenantContext = Depends(require_permission("audit:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[AuditLogOut]:
    """Read-only endpoint strictly scoped to the caller's verified organization."""
    stmt = (
        select(AuditLog)
        .where(AuditLog.organization_id == ctx.organization_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    if action:
        stmt = stmt.where(AuditLog.action == action)
    res = await session.execute(stmt)
    return [AuditLogOut.model_validate(a) for a in res.scalars().all()]
