"""Pydantic schemas for User Management endpoints."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str
    status: str
    is_email_verified: bool
    mfa_enabled: bool
    locale: str
    timezone: str
    last_login_at: datetime | None
    created_at: datetime


class UserUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    locale: str | None = Field(default=None, max_length=16)
    timezone: str | None = Field(default=None, max_length=64)


class EmailChangeRequest(BaseModel):
    new_email: EmailStr
    current_password: str = Field(min_length=1, max_length=128)


class AccountDeactivateRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    confirm_delete: bool = False


class UserDataExport(BaseModel):
    profile: UserOut
    organization_ids: list[UUID]
    exported_at: datetime
