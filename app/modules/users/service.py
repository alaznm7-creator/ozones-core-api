"""User Management service."""

from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, ConflictError
from app.modules.auth.models import ActionToken
from app.modules.auth.repository import AuthRepository
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import (
    AccountDeactivateRequest,
    EmailChangeRequest,
    UserDataExport,
    UserOut,
    UserUpdateRequest,
)
from app.security.crypto import generate_opaque_token, hash_token, verify_password


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = UserRepository(session)
        self.auth_repo = AuthRepository(session)

    async def update_profile(self, user: User, payload: UserUpdateRequest) -> User:
        if payload.full_name is not None:
            user.full_name = payload.full_name.strip()
        if payload.locale is not None:
            user.locale = payload.locale
        if payload.timezone is not None:
            user.timezone = payload.timezone
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def request_email_change(self, user: User, payload: EmailChangeRequest) -> str:
        if not verify_password(payload.current_password, user.password_hash):
            raise AuthenticationError("Current password is incorrect.", code="INVALID_CREDENTIALS")
        new_email = payload.new_email.lower()
        existing = await self.repo.get_by_email(new_email)
        if existing is not None:
            raise ConflictError("Email address is already in use.", code="EMAIL_EXISTS")
        user.email = new_email
        user.is_email_verified = False
        raw_token = generate_opaque_token(32)
        await self.auth_repo.create_action_token(
            ActionToken(
                user_id=user.id,
                purpose="verify_email",
                token_hash=hash_token(raw_token),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
        )
        await self.session.commit()
        return raw_token

    async def deactivate_account(self, user: User, payload: AccountDeactivateRequest) -> None:
        if not verify_password(payload.current_password, user.password_hash):
            raise AuthenticationError("Current password is incorrect.", code="INVALID_CREDENTIALS")
        now = datetime.now(timezone.utc)
        user.status = "disabled"
        if payload.confirm_delete:
            user.deleted_at = now
        await self.auth_repo.revoke_all_user_sessions(user.id)
        await self.session.commit()

    async def export_data(self, user: User) -> UserDataExport:
        org_ids = await self.repo.list_user_organization_ids(user.id)
        return UserDataExport(
            profile=UserOut.model_validate(user),
            organization_ids=org_ids,
            exported_at=datetime.now(timezone.utc),
        )
