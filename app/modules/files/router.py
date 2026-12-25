"""FastAPI router for tenant-isolated File Management."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.core.exceptions import NotFoundError
from app.core.tenant import TenantContext
from app.database.session import get_db_session
from app.modules.auth.schemas import MessageResponse
from app.modules.files.schemas import FileMetadataUpdateRequest, FileOut, FileSignedUrlResponse
from app.modules.files.service import FileRepository, FileService

router = APIRouter(prefix="/files", tags=["File Management"])


@router.get("", response_model=list[FileOut])
async def list_files(
    ctx: TenantContext = Depends(require_permission("files:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[FileOut]:
    files = await FileRepository(session).list_files(ctx.organization_id)
    return [FileOut.model_validate(f) for f in files]


@router.post("/upload", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    description: str | None = Form(default=None),
    ctx: TenantContext = Depends(require_permission("files:write")),
    session: AsyncSession = Depends(get_db_session),
) -> FileOut:
    data = await file.read()
    record = await FileService(session).upload_file(
        ctx=ctx,
        filename=file.filename or "upload.bin",
        content_type=file.content_type or "application/octet-stream",
        data=data,
        description=description,
    )
    return FileOut.model_validate(record)


@router.get("/{file_id}", response_model=FileOut)
async def get_file_metadata(
    file_id: UUID,
    ctx: TenantContext = Depends(require_permission("files:read")),
    session: AsyncSession = Depends(get_db_session),
) -> FileOut:
    record = await FileRepository(session).get_file(ctx.organization_id, file_id)
    if record is None:
        raise NotFoundError("File not found.")
    return FileOut.model_validate(record)


@router.get("/{file_id}/download")
async def download_file(
    file_id: UUID,
    ctx: TenantContext = Depends(require_permission("files:read")),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    record, content = await FileService(session).download_file(ctx, file_id)
    return Response(
        content=content,
        media_type=record.content_type,
        headers={"Content-Disposition": f'attachment; filename="{record.original_filename}"'},
    )


@router.get("/{file_id}/signed-url", response_model=FileSignedUrlResponse)
async def get_signed_url(
    file_id: UUID,
    ctx: TenantContext = Depends(require_permission("files:read")),
    session: AsyncSession = Depends(get_db_session),
) -> FileSignedUrlResponse:
    url = await FileService(session).get_signed_url(ctx, file_id)
    return FileSignedUrlResponse(
        file_id=file_id,
        signed_url=url,
        download_endpoint=f"/api/v1/files/{file_id}/download",
    )


@router.patch("/{file_id}", response_model=FileOut)
async def update_file_metadata(
    file_id: UUID,
    payload: FileMetadataUpdateRequest,
    ctx: TenantContext = Depends(require_permission("files:write")),
    session: AsyncSession = Depends(get_db_session),
) -> FileOut:
    record = await FileService(session).update_metadata(ctx, file_id, payload)
    return FileOut.model_validate(record)


@router.delete("/{file_id}", response_model=MessageResponse)
async def delete_file(
    file_id: UUID,
    ctx: TenantContext = Depends(require_permission("files:write")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await FileService(session).delete_file(ctx, file_id)
    return MessageResponse(message="File deleted.")
