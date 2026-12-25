"""API Keys schemas, service, and router (single-show raw key, SHA-256 hash stored only)."""

from datetime import datetime, timedelta, timezone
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
from app.modules.platform.models import APIKey
from app.modules.rate_limiting.api_key_limits import api_key_limit_cache
from app.security.crypto import generate_api_key


class APIKeyCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    scopes: list[str] = Field(default_factory=list)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=10000)
    expires_in_days: int | None = Field(default=90, ge=1, le=3650)


class APIKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    name: str
    key_prefix: str
    scopes_json: list
    rate_limit_per_minute: int | None
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class APIKeyCreatedOut(BaseModel):
    api_key: APIKeyOut
    raw_key: str  # Displayed ONCE at creation/rotation; never stored or retrievable again.


class APIKeyService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = get_settings()

    async def list_keys(self, organization_id: UUID) -> list[APIKey]:
        res = await self.session.execute(
            select(APIKey)
            .where(APIKey.organization_id == organization_id)
            .order_by(APIKey.created_at.desc())
        )
        return list(res.scalars().all())

    async def create_key(self, ctx: TenantContext, payload: APIKeyCreateRequest) -> APIKeyCreatedOut:
        raw_key, visible_prefix, key_hash = generate_api_key(self.settings.API_KEY_PREFIX)
        expires_at = (
            datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
            if payload.expires_in_days
            else None
        )
        record = APIKey(
            organization_id=ctx.organization_id,
            created_by_user_id=ctx.user_id,
            name=payload.name.strip(),
            key_prefix=visible_prefix,
            key_hash=key_hash,
            scopes_json=payload.scopes,
            rate_limit_per_minute=payload.rate_limit_per_minute,
            expires_at=expires_at,
        )
        self.session.add(record)
        await self.session.commit()
        await self.session.refresh(record)
        return APIKeyCreatedOut(api_key=APIKeyOut.model_validate(record), raw_key=raw_key)

    async def revoke_key(self, ctx: TenantContext, key_id: UUID) -> None:
        res = await self.session.execute(
            select(APIKey).where(APIKey.organization_id == ctx.organization_id, APIKey.id == key_id)
        )
        record = res.scalar_one_or_none()
        if record is None:
            raise NotFoundError("API key not found.")
        record.revoked_at = datetime.now(timezone.utc)
        await self.session.commit()
        api_key_limit_cache.invalidate(record.key_hash)

    async def rotate_key(self, ctx: TenantContext, key_id: UUID) -> APIKeyCreatedOut:
        res = await self.session.execute(
            select(APIKey).where(APIKey.organization_id == ctx.organization_id, APIKey.id == key_id)
        )
        old = res.scalar_one_or_none()
        if old is None:
            raise NotFoundError("API key not found.")
        old.revoked_at = datetime.now(timezone.utc)
        api_key_limit_cache.invalidate(old.key_hash)
        raw_key, visible_prefix, key_hash = generate_api_key(self.settings.API_KEY_PREFIX)
        new_key = APIKey(
            organization_id=ctx.organization_id,
            created_by_user_id=ctx.user_id,
            name=old.name,
            key_prefix=visible_prefix,
            key_hash=key_hash,
            scopes_json=old.scopes_json,
            rate_limit_per_minute=old.rate_limit_per_minute,
            expires_at=old.expires_at,
        )
        self.session.add(new_key)
        await self.session.commit()
        await self.session.refresh(new_key)
        return APIKeyCreatedOut(api_key=APIKeyOut.model_validate(new_key), raw_key=raw_key)


router = APIRouter(prefix="/api-keys", tags=["API Keys"])


@router.get("", response_model=list[APIKeyOut])
async def list_api_keys(
    ctx: TenantContext = Depends(require_permission("api_keys:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[APIKeyOut]:
    keys = await APIKeyService(session).list_keys(ctx.organization_id)
    return [APIKeyOut.model_validate(k) for k in keys]


@router.post("", response_model=APIKeyCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    payload: APIKeyCreateRequest,
    ctx: TenantContext = Depends(require_permission("api_keys:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> APIKeyCreatedOut:
    return await APIKeyService(session).create_key(ctx, payload)


@router.post("/{key_id}/revoke", response_model=MessageResponse)
async def revoke_api_key(
    key_id: UUID,
    ctx: TenantContext = Depends(require_permission("api_keys:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await APIKeyService(session).revoke_key(ctx, key_id)
    return MessageResponse(message="API key revoked.")


@router.post("/{key_id}/rotate", response_model=APIKeyCreatedOut)
async def rotate_api_key(
    key_id: UUID,
    ctx: TenantContext = Depends(require_permission("api_keys:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> APIKeyCreatedOut:
    return await APIKeyService(session).rotate_key(ctx, key_id)
