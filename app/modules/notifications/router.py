"""Notifications REST router (in-app notifications and user preferences)."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_context
from app.core.exceptions import NotFoundError
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.auth.schemas import MessageResponse
from app.modules.notifications.models import Notification, NotificationPreference


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel: str
    title: str
    body: str
    read_at: datetime | None
    created_at: datetime


class NotificationPreferencesPayload(BaseModel):
    email_enabled: bool = True
    in_app_enabled: bool = True


router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("", response_model=list[NotificationOut])
async def list_my_notifications(
    ctx: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db_session),
) -> list[NotificationOut]:
    res = await session.execute(
        select(Notification)
        .where(
            Notification.organization_id == ctx.organization_id,
            Notification.user_id == ctx.user_id,
        )
        .order_by(Notification.created_at.desc())
        .limit(100)
    )
    return [NotificationOut.model_validate(n) for n in res.scalars().all()]


@router.post("/{notification_id}/read", response_model=MessageResponse)
async def mark_notification_read(
    notification_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    res = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.organization_id == ctx.organization_id,
            Notification.user_id == ctx.user_id,
        )
    )
    notif = res.scalar_one_or_none()
    if notif is None:
        raise NotFoundError("Notification not found.")
    notif.read_at = datetime.now(timezone.utc)
    await session.commit()
    return MessageResponse(message="Notification marked as read.")


@router.get("/preferences", response_model=NotificationPreferencesPayload)
async def get_preferences(
    ctx: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationPreferencesPayload:
    res = await session.execute(
        select(NotificationPreference).where(
            NotificationPreference.organization_id == ctx.organization_id,
            NotificationPreference.user_id == ctx.user_id,
        )
    )
    pref = res.scalar_one_or_none()
    if pref is None:
        return NotificationPreferencesPayload(email_enabled=True, in_app_enabled=True)
    return NotificationPreferencesPayload(
        email_enabled=pref.email_enabled, in_app_enabled=pref.in_app_enabled
    )


@router.put("/preferences", response_model=NotificationPreferencesPayload)
async def update_preferences(
    payload: NotificationPreferencesPayload,
    ctx: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationPreferencesPayload:
    res = await session.execute(
        select(NotificationPreference).where(
            NotificationPreference.organization_id == ctx.organization_id,
            NotificationPreference.user_id == ctx.user_id,
        )
    )
    pref = res.scalar_one_or_none()
    if pref is None:
        pref = NotificationPreference(
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email_enabled=payload.email_enabled,
            in_app_enabled=payload.in_app_enabled,
        )
        session.add(pref)
    else:
        pref.email_enabled = payload.email_enabled
        pref.in_app_enabled = payload.in_app_enabled
    await session.commit()
    return payload
