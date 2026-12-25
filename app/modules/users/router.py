"""FastAPI router for User Management."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.database.session import get_db_session
from app.modules.auth.schemas import MessageResponse
from app.modules.users.models import User
from app.modules.users.schemas import (
    AccountDeactivateRequest,
    EmailChangeRequest,
    UserDataExport,
    UserOut,
    UserUpdateRequest,
)
from app.modules.users.service import UserService

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/me", response_model=UserOut)
async def get_me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut)
async def update_me(
    payload: UserUpdateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserOut:
    updated = await UserService(session).update_profile(user, payload)
    return UserOut.model_validate(updated)


@router.post("/me/change-email", response_model=MessageResponse)
async def change_email(
    payload: EmailChangeRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await UserService(session).request_email_change(user, payload)
    return MessageResponse(message="Email updated. Please verify your new email address.")


@router.post("/me/deactivate", response_model=MessageResponse)
async def deactivate_me(
    payload: AccountDeactivateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await UserService(session).deactivate_account(user, payload)
    return MessageResponse(message="Account deactivated and all sessions revoked.")


@router.get("/me/export", response_model=UserDataExport)
async def export_my_data(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserDataExport:
    return await UserService(session).export_data(user)
