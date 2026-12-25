"""Pydantic schemas for RBAC roles and permissions."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    description: str
    scope: str


class RoleCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    permission_codes: list[str] = Field(default_factory=list)


class RoleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    permission_codes: list[str] | None = None


class RoleOut(BaseModel):
    id: UUID
    organization_id: UUID | None
    name: str
    description: str | None
    is_system: bool
    permission_codes: list[str]


class RoleAssignRequest(BaseModel):
    role_id: UUID
