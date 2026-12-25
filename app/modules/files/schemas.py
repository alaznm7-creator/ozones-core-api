"""Pydantic schemas for File Management."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    owner_user_id: UUID | None
    storage_backend: str
    original_filename: str
    content_type: str
    size_bytes: int
    sha256_checksum: str
    description: str | None
    created_at: datetime


class FileMetadataUpdateRequest(BaseModel):
    original_filename: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=500)


class FileSignedUrlResponse(BaseModel):
    file_id: UUID
    signed_url: str | None
    download_endpoint: str
