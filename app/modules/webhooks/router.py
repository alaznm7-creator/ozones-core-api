"""Outbound Webhooks router with SSRF guard, Fernet-encrypted secrets at rest, and secret rotation (KI-009)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.config.settings import get_settings
from app.core.exceptions import NotFoundError
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.auth.schemas import MessageResponse
from app.modules.platform.models import WebhookDelivery, WebhookEndpoint
from app.modules.webhooks.ssrf import validate_webhook_url
from app.security.crypto import generate_opaque_token
from app.security.secrets_crypto import encrypt_secret


class WebhookEndpointCreateRequest(BaseModel):
    url: str = Field(min_length=8, max_length=512)
    events: list[str] = Field(min_length=1)


class WebhookEndpointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    url: str
    events_json: list
    is_active: bool
    created_at: datetime


class WebhookEndpointCreatedOut(BaseModel):
    endpoint: WebhookEndpointOut
    signing_secret: str  # Shown ONCE at creation/rotation; encrypted with MultiFernet at rest.


class WebhookDeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    endpoint_id: UUID
    event_id: str
    event_type: str
    attempts: int
    status: str
    last_status_code: int | None
    last_error: str | None
    created_at: datetime


router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


@router.get("/endpoints", response_model=list[WebhookEndpointOut])
async def list_endpoints(
    ctx: TenantContext = Depends(require_permission("webhooks:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[WebhookEndpointOut]:
    res = await session.execute(
        select(WebhookEndpoint)
        .where(WebhookEndpoint.organization_id == ctx.organization_id)
        .order_by(WebhookEndpoint.created_at.desc())
    )
    return [WebhookEndpointOut.model_validate(e) for e in res.scalars().all()]


@router.post("/endpoints", response_model=WebhookEndpointCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_endpoint(
    payload: WebhookEndpointCreateRequest,
    ctx: TenantContext = Depends(require_permission("webhooks:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> WebhookEndpointCreatedOut:
    settings = get_settings()
    safe_url = validate_webhook_url(payload.url, require_https=(settings.ENVIRONMENT == "production"))
    signing_secret = f"whsec_{generate_opaque_token(32)}"
    encrypted = encrypt_secret(signing_secret, settings.active_webhook_encryption_keys)
    endpoint = WebhookEndpoint(
        organization_id=ctx.organization_id,
        url=safe_url,
        signing_secret_encrypted=encrypted,
        events_json=payload.events,
        is_active=True,
    )
    session.add(endpoint)
    await session.commit()
    await session.refresh(endpoint)
    return WebhookEndpointCreatedOut(
        endpoint=WebhookEndpointOut.model_validate(endpoint),
        signing_secret=signing_secret,
    )


@router.post("/endpoints/{endpoint_id}/rotate-secret", response_model=WebhookEndpointCreatedOut)
async def rotate_endpoint_secret(
    endpoint_id: UUID,
    ctx: TenantContext = Depends(require_permission("webhooks:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> WebhookEndpointCreatedOut:
    settings = get_settings()
    res = await session.execute(
        select(WebhookEndpoint).where(
            WebhookEndpoint.organization_id == ctx.organization_id,
            WebhookEndpoint.id == endpoint_id,
        )
    )
    endpoint = res.scalar_one_or_none()
    if endpoint is None:
        raise NotFoundError("Webhook endpoint not found.")
    new_secret = f"whsec_{generate_opaque_token(32)}"
    endpoint.signing_secret_encrypted = encrypt_secret(new_secret, settings.active_webhook_encryption_keys)
    await session.commit()
    await session.refresh(endpoint)
    return WebhookEndpointCreatedOut(
        endpoint=WebhookEndpointOut.model_validate(endpoint),
        signing_secret=new_secret,
    )


@router.delete("/endpoints/{endpoint_id}", response_model=MessageResponse)
async def deactivate_endpoint(
    endpoint_id: UUID,
    ctx: TenantContext = Depends(require_permission("webhooks:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    res = await session.execute(
        select(WebhookEndpoint).where(
            WebhookEndpoint.organization_id == ctx.organization_id,
            WebhookEndpoint.id == endpoint_id,
        )
    )
    endpoint = res.scalar_one_or_none()
    if endpoint is None:
        raise NotFoundError("Webhook endpoint not found.")
    endpoint.is_active = False
    await session.commit()
    return MessageResponse(message="Webhook endpoint deactivated.")


@router.get("/deliveries", response_model=list[WebhookDeliveryOut])
async def list_deliveries(
    ctx: TenantContext = Depends(require_permission("webhooks:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[WebhookDeliveryOut]:
    res = await session.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.organization_id == ctx.organization_id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(100)
    )
    return [WebhookDeliveryOut.model_validate(d) for d in res.scalars().all()]
