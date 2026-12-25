"""Repository layer for Users, Sessions, RefreshTokens, and ActionTokens."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import ActionToken, RefreshToken, UserSession
from app.modules.users.models import User


class AuthRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_user_by_email(self, email: str) -> User | None:
        result = await self.session.execute(
            select(User).where(User.email == email.lower(), User.deleted_at.is_(None))
        )
        return result.scalar_one_or_none()

    async def get_user_by_id(self, user_id: UUID) -> User | None:
        result = await self.session.execute(
            select(User).where(User.id == user_id, User.deleted_at.is_(None))
        )
        return result.scalar_one_or_none()

    async def create_user(self, user: User) -> User:
        self.session.add(user)
        await self.session.flush()
        return user

    async def create_session(self, user_session: UserSession) -> UserSession:
        self.session.add(user_session)
        await self.session.flush()
        return user_session

    async def list_user_sessions(self, user_id: UUID) -> list[UserSession]:
        result = await self.session.execute(
            select(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .order_by(UserSession.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_session(self, session_id: UUID, user_id: UUID) -> UserSession | None:
        result = await self.session.execute(
            select(UserSession).where(UserSession.id == session_id, UserSession.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def revoke_session(self, session_id: UUID) -> None:
        now = datetime.now(timezone.utc)
        await self.session.execute(
            update(UserSession)
            .where(UserSession.id == session_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.session_id == session_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    async def revoke_all_user_sessions(
        self, user_id: UUID, except_session_id: UUID | None = None
    ) -> None:
        now = datetime.now(timezone.utc)
        sess_stmt = update(UserSession).where(
            UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
        )
        tok_stmt = update(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
        )
        if except_session_id is not None:
            sess_stmt = sess_stmt.where(UserSession.id != except_session_id)
            tok_stmt = tok_stmt.where(RefreshToken.session_id != except_session_id)
        await self.session.execute(sess_stmt.values(revoked_at=now))
        await self.session.execute(tok_stmt.values(revoked_at=now))

    async def create_refresh_token(self, token: RefreshToken) -> RefreshToken:
        self.session.add(token)
        await self.session.flush()
        return token

    async def get_refresh_token_by_hash(self, token_hash: str) -> RefreshToken | None:
        result = await self.session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        )
        return result.scalar_one_or_none()

    async def revoke_token_family(self, family_id: UUID) -> None:
        now = datetime.now(timezone.utc)
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    async def create_action_token(self, action_token: ActionToken) -> ActionToken:
        self.session.add(action_token)
        await self.session.flush()
        return action_token

    async def get_action_token(self, token_hash: str, purpose: str) -> ActionToken | None:
        result = await self.session.execute(
            select(ActionToken)
            .where(ActionToken.token_hash == token_hash, ActionToken.purpose == purpose)
            .with_for_update()
        )
        return result.scalar_one_or_none()
