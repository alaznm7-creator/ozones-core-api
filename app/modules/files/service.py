"""File Management repository and service strictly scoped by organization_id."""

import hashlib
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.core.exceptions import NotFoundError
from app.core.tenant import TenantContext
from app.integrations.storage.base import LocalStorageProvider, S3StorageProvider, StorageProvider
from app.modules.files.models import StoredFile
from app.modules.files.schemas import FileMetadataUpdateRequest
from app.modules.files.validation import build_storage_key, sanitize_filename, validate_upload


def get_storage_provider() -> StorageProvider:
    settings = get_settings()
    if settings.STORAGE_BACKEND == "s3":
        return S3StorageProvider(
            bucket=settings.S3_BUCKET,
            region=settings.S3_REGION,
            endpoint_url=settings.S3_ENDPOINT_URL,
            access_key_id=settings.S3_ACCESS_KEY_ID,
            secret_access_key=settings.S3_SECRET_ACCESS_KEY,
        )
    return LocalStorageProvider(base_path=settings.STORAGE_LOCAL_PATH)


class FileRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_files(self, organization_id: UUID) -> list[StoredFile]:
        res = await self.session.execute(
            select(StoredFile)
            .where(StoredFile.organization_id == organization_id, StoredFile.is_deleted.is_(False))
            .order_by(StoredFile.created_at.desc())
        )
        return list(res.scalars().all())

    async def get_file(self, organization_id: UUID, file_id: UUID) -> StoredFile | None:
        res = await self.session.execute(
            select(StoredFile).where(
                StoredFile.organization_id == organization_id,
                StoredFile.id == file_id,
                StoredFile.is_deleted.is_(False),
            )
        )
        return res.scalar_one_or_none()


class FileService:
    def __init__(self, session: AsyncSession, storage: StorageProvider | None = None) -> None:
        self.session = session
        self.repo = FileRepository(session)
        self.settings = get_settings()
        self.storage = storage or get_storage_provider()

    async def upload_file(
        self,
        ctx: TenantContext,
        filename: str,
        content_type: str,
        data: bytes,
        description: str | None = None,
    ) -> StoredFile:
        safe_name = sanitize_filename(filename)
        validated_mime = validate_upload(
            content_type=content_type,
            size_bytes=len(data),
            max_size_bytes=self.settings.STORAGE_MAX_FILE_SIZE_BYTES,
        )
        storage_key = build_storage_key(ctx.organization_id, safe_name)
        checksum = hashlib.sha256(data).hexdigest()

        await self.storage.put_object(storage_key, data, validated_mime)

        record = StoredFile(
            organization_id=ctx.organization_id,
            owner_user_id=ctx.user_id,
            storage_backend=self.settings.STORAGE_BACKEND,
            storage_key=storage_key,
            original_filename=safe_name,
            content_type=validated_mime,
            size_bytes=len(data),
            sha256_checksum=checksum,
            description=description,
        )
        self.session.add(record)
        await self.session.commit()
        await self.session.refresh(record)
        return record

    async def download_file(self, ctx: TenantContext, file_id: UUID) -> tuple[StoredFile, bytes]:
        record = await self.repo.get_file(ctx.organization_id, file_id)
        if record is None:
            raise NotFoundError("File not found.")
        content = await self.storage.get_object(record.storage_key)
        return record, content

    async def get_signed_url(self, ctx: TenantContext, file_id: UUID) -> str | None:
        record = await self.repo.get_file(ctx.organization_id, file_id)
        if record is None:
            raise NotFoundError("File not found.")
        return await self.storage.generate_signed_url(
            record.storage_key, expires_seconds=self.settings.S3_SIGNED_URL_EXPIRE_SECONDS
        )

    async def update_metadata(
        self, ctx: TenantContext, file_id: UUID, payload: FileMetadataUpdateRequest
    ) -> StoredFile:
        record = await self.repo.get_file(ctx.organization_id, file_id)
        if record is None:
            raise NotFoundError("File not found.")
        if payload.original_filename is not None:
            record.original_filename = sanitize_filename(payload.original_filename)
        if payload.description is not None:
            record.description = payload.description
        await self.session.commit()
        await self.session.refresh(record)
        return record

    async def delete_file(self, ctx: TenantContext, file_id: UUID) -> None:
        record = await self.repo.get_file(ctx.organization_id, file_id)
        if record is None:
            raise NotFoundError("File not found.")
        await self.storage.delete_object(record.storage_key)
        record.is_deleted = True
        await self.session.commit()
