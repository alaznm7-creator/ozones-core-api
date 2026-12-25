"""Authentication business logic service."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.core.exceptions import AuthenticationError, BadRequestError, ConflictError, NotFoundError
from app.database.session import apply_tenant_rls_context
from app.modules.auth.models import ActionToken, RefreshToken, UserSession
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenPairResponse,
)
from app.modules.auth.security_rules import (
    classify_refresh_reuse,
    compute_lockout_state,
    is_account_locked,
)
from app.modules.organizations.models import OrganizationMembership
from app.modules.users.models import User
from app.security.crypto import (
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.security.jwt import create_access_token


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = AuthRepository(session)
        self.settings = get_settings()

    async def register(self, payload: RegisterRequest) -> tuple[User, str]:
        """Register a new user and return (user, raw_email_verification_token)."""
        email = payload.email.lower()
        existing = await self.repo.get_user_by_email(email)
        if existing is not None:
            raise ConflictError("An account with this email already exists.", code="EMAIL_EXISTS")

        user = User(
            email=email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name.strip(),
            locale=payload.locale,
            timezone=payload.timezone,
            status="active",
            is_email_verified=False,
        )
        await self.repo.create_user(user)

        raw_token = generate_opaque_token(32)
        await self.repo.create_action_token(
            ActionToken(
                user_id=user.id,
                purpose="verify_email",
                token_hash=hash_token(raw_token),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
        )
        await self.session.commit()
        await self.session.refresh(user)
        return user, raw_token

    async def login(
        self,
        payload: LoginRequest,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> TokenPairResponse:
        now = datetime.now(timezone.utc)
        user = await self.repo.get_user_by_email(payload.email.lower())
        if user is None or user.status != "active":
            raise AuthenticationError("Invalid email or password.", code="INVALID_CREDENTIALS")

        if is_account_locked(user.locked_until, now=now):
            raise AuthenticationError(
                "Account temporarily locked due to repeated failed login attempts.",
                code="ACCOUNT_LOCKED",
            )

        if not verify_password(payload.password, user.password_hash):
            new_count, locked_until = compute_lockout_state(
                failed_attempts=user.failed_login_attempts,
                max_attempts=self.settings.LOGIN_MAX_ATTEMPTS,
                lockout_minutes=self.settings.LOGIN_LOCKOUT_MINUTES,
                now=now,
            )
            user.failed_login_attempts = new_count
            user.locked_until = locked_until
            await self.session.commit()
            raise AuthenticationError("Invalid email or password.", code="INVALID_CREDENTIALS")

        # Validate optional requested organization membership before embedding in JWT.
        default_org_id: UUID | None = None
        if payload.organization_id is not None:
            await apply_tenant_rls_context(self.session, payload.organization_id)
            membership = await self.session.execute(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == payload.organization_id,
                    OrganizationMembership.user_id == user.id,
                    OrganizationMembership.status == "active",
                )
            )
            if membership.scalar_one_or_none() is None and not user.is_superadmin:
                raise AuthenticationError(
                    "You are not a member of the requested organization.",
                    code="TENANT_ACCESS_DENIED",
                )
            default_org_id = payload.organization_id

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now

        user_session = UserSession(
            user_id=user.id,
            device_name=payload.device_name,
            ip_address=ip_address,
            user_agent=user_agent,
            last_seen_at=now,
        )
        await self.repo.create_session(user_session)

        raw_refresh = generate_opaque_token(48)
        family_id = uuid4()
        await self.repo.create_refresh_token(
            RefreshToken(
                session_id=user_session.id,
                user_id=user.id,
                token_hash=hash_token(raw_refresh),
                family_id=family_id,
                expires_at=now + timedelta(days=self.settings.REFRESH_TOKEN_EXPIRE_DAYS),
            )
        )

        access_token, _, expires_at = create_access_token(
            subject_user_id=user.id,
            session_id=user_session.id,
            organization_id=default_org_id,
            is_superadmin=user.is_superadmin,
        )
        await self.session.commit()
        return TokenPairResponse(
            access_token=access_token,
            refresh_token=raw_refresh,
            expires_at=expires_at,
            session_id=user_session.id,
        )

    async def refresh_tokens(self, raw_refresh_token: str) -> TokenPairResponse:
        now = datetime.now(timezone.utc)
        token_hash = hash_token(raw_refresh_token)
        stored = await self.repo.get_refresh_token_by_hash(token_hash)
        if stored is None:
            raise AuthenticationError("Invalid refresh token.", code="INVALID_REFRESH_TOKEN")

        state = classify_refresh_reuse(
            used_at=stored.used_at,
            revoked_at=stored.revoked_at,
            expires_at=stored.expires_at,
            grace_seconds=self.settings.REFRESH_TOKEN_REUSE_GRACE_SECONDS,
            now=now,
        )
        if state == "reuse_detected":
            # Potential token theft: revoke entire family and session immediately.
            await self.repo.revoke_token_family(stored.family_id)
            await self.repo.revoke_session(stored.session_id)
            await self.session.commit()
            raise AuthenticationError(
                "Refresh token reuse detected. Session has been revoked.",
                code="TOKEN_REUSE_DETECTED",
            )
        if state in ("revoked", "expired"):
            raise AuthenticationError("Refresh token is expired or revoked.", code="INVALID_REFRESH_TOKEN")
        if state == "grace":
            raise AuthenticationError(
                "Token was just rotated; retry with the newest refresh token.",
                code="TOKEN_ALREADY_ROTATED",
            )

        user = await self.repo.get_user_by_id(stored.user_id)
        if user is None or user.status != "active":
            await self.repo.revoke_session(stored.session_id)
            await self.session.commit()
            raise AuthenticationError("User account is inactive.", code="USER_INACTIVE")

        new_raw_refresh = generate_opaque_token(48)
        new_record = RefreshToken(
            session_id=stored.session_id,
            user_id=user.id,
            token_hash=hash_token(new_raw_refresh),
            family_id=stored.family_id,
            expires_at=now + timedelta(days=self.settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
        await self.repo.create_refresh_token(new_record)

        stored.used_at = now
        stored.replaced_by_token_id = new_record.id

        access_token, _, expires_at = create_access_token(
            subject_user_id=user.id,
            session_id=stored.session_id,
            is_superadmin=user.is_superadmin,
        )
        await self.session.commit()
        return TokenPairResponse(
            access_token=access_token,
            refresh_token=new_raw_refresh,
            expires_at=expires_at,
            session_id=stored.session_id,
        )

    async def logout(self, session_id: UUID) -> None:
        await self.repo.revoke_session(session_id)
        await self.session.commit()

    async def list_sessions(self, user_id: UUID) -> list[UserSession]:
        return await self.repo.list_user_sessions(user_id)

    async def revoke_user_session(self, user_id: UUID, session_id: UUID) -> None:
        user_session = await self.repo.get_session(session_id, user_id)
        if user_session is None:
            raise NotFoundError("Session not found.")
        await self.repo.revoke_session(session_id)
        await self.session.commit()

    async def verify_email(self, raw_token: str) -> None:
        now = datetime.now(timezone.utc)
        record = await self.repo.get_action_token(hash_token(raw_token), "verify_email")
        if record is None or record.consumed_at is not None or now >= record.expires_at:
            raise BadRequestError("Invalid or expired verification token.", code="INVALID_ACTION_TOKEN")
        user = await self.repo.get_user_by_id(record.user_id)
        if user is None:
            raise NotFoundError("User not found.")
        user.is_email_verified = True
        record.consumed_at = now
        await self.session.commit()

    async def request_email_verification(self, email: str) -> str | None:
        user = await self.repo.get_user_by_email(email.lower())
        if user is None or user.is_email_verified:
            return None
        raw_token = generate_opaque_token(32)
        await self.repo.create_action_token(
            ActionToken(
                user_id=user.id,
                purpose="verify_email",
                token_hash=hash_token(raw_token),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
        )
        await self.session.commit()
        return raw_token

    async def forgot_password(self, payload: ForgotPasswordRequest) -> str | None:
        """Always return neutrally to prevent user enumeration."""
        user = await self.repo.get_user_by_email(payload.email.lower())
        if user is None or user.status != "active":
            return None
        raw_token = generate_opaque_token(32)
        await self.repo.create_action_token(
            ActionToken(
                user_id=user.id,
                purpose="reset_password",
                token_hash=hash_token(raw_token),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        await self.session.commit()
        return raw_token

    async def reset_password(self, payload: ResetPasswordRequest) -> None:
        now = datetime.now(timezone.utc)
        record = await self.repo.get_action_token(hash_token(payload.token), "reset_password")
        if record is None or record.consumed_at is not None or now >= record.expires_at:
            raise BadRequestError("Invalid or expired reset token.", code="INVALID_ACTION_TOKEN")
        user = await self.repo.get_user_by_id(record.user_id)
        if user is None:
            raise NotFoundError("User not found.")
        user.password_hash = hash_password(payload.new_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        record.consumed_at = now
        await self.repo.revoke_all_user_sessions(user.id)
        await self.session.commit()

    async def change_password(
        self, user: User, current_session_id: UUID, payload: ChangePasswordRequest
    ) -> None:
        if not verify_password(payload.current_password, user.password_hash):
            raise AuthenticationError("Current password is incorrect.", code="INVALID_CREDENTIALS")
        user.password_hash = hash_password(payload.new_password)
        await self.repo.revoke_all_user_sessions(user.id, except_session_id=current_session_id)
        await self.session.commit()
