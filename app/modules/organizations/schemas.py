"""Pydantic schemas for Organizations, Members, Teams, and Invitations."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class OrganizationCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9][a-z0-9\-]*[a-z0-9]$")
    default_currency: str = Field(default="USD", min_length=3, max_length=3)


class OrganizationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    owner_user_id: UUID
    status: str
    default_currency: str
    created_at: datetime


class MemberOut(BaseModel):
    user_id: UUID
    email: EmailStr
    full_name: str
    status: str
    role_ids: list[UUID]


class OwnershipTransferRequest(BaseModel):
    new_owner_user_id: UUID


class TeamCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class TeamUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class TeamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    name: str
    description: str | None
    created_at: datetime


class TeamMemberAddRequest(BaseModel):
    user_id: UUID


class InvitationCreateRequest(BaseModel):
    email: EmailStr
    role_id: UUID | None = None
    expires_in_hours: int = Field(default=72, ge=1, le=336)


class InvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    email: EmailStr
    role_id: UUID | None
    status: str
    expires_at: datetime
    created_at: datetime


class InvitationTokenRequest(BaseModel):
    token: str = Field(min_length=16, max_length=512)
