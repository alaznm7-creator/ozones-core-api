"""FastAPI router for Authentication and session management."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_session_id, get_current_user
from app.database.session import get_db_session
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    ResetPasswordRequest,
    SessionOut,
    TokenPairResponse,
    VerifyEmailRequest,
)
from app.modules.auth.service import AuthService
from app.modules.users.models import User
from app.workers.queue import enqueue_email_task

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> RegisterResponse:
    service = AuthService(session)
    user, raw_token = await service.register(payload)
    arq_pool = getattr(request.app.state, "arq_pool", None)
    try:
        enqueue_result = await enqueue_email_task(
            arq_pool=arq_pool,
            recipient=user.email,
            subject="Verify your Ozones Core email address",
            body=f"Use this verification token: {raw_token}",
            idempotency_key=f"verify_email:{user.id}",
        )
        enqueued = enqueue_result.get("status") == "enqueued"
    except Exception:
        enqueued = False
    msg = (
        "Account created. A verification email has been queued."
        if enqueued
        else "Account created, but the verification email could not be queued right now. Please retry via resend-verification."
    )
    return RegisterResponse(
        user_id=user.id,
        email=user.email,
        is_email_verified=user.is_email_verified,
        message=msg,
    )


@router.post("/login", response_model=TokenPairResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> TokenPairResponse:
    service = AuthService(session)
    ip = request.client.host if request.client else None
    ua = request.headers.get("User-Agent")
    return await service.login(payload, ip_address=ip, user_agent=ua)


@router.post("/refresh", response_model=TokenPairResponse)
async def refresh(
    payload: RefreshTokenRequest,
    session: AsyncSession = Depends(get_db_session),
) -> TokenPairResponse:
    service = AuthService(session)
    return await service.refresh_tokens(payload.refresh_token)


@router.post("/logout", response_model=MessageResponse)
async def logout(
    session_id: UUID = Depends(get_current_session_id),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = AuthService(session)
    await service.logout(session_id)
    return MessageResponse(message="Logged out successfully.")


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[SessionOut]:
    service = AuthService(session)
    sessions = await service.list_sessions(user.id)
    return [SessionOut.model_validate(s) for s in sessions]


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def revoke_session(
    session_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = AuthService(session)
    await service.revoke_user_session(user.id, session_id)
    return MessageResponse(message="Session revoked.")


@router.post("/verify-email", response_model=MessageResponse)
async def verify_email(
    payload: VerifyEmailRequest,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = AuthService(session)
    await service.verify_email(payload.token)
    return MessageResponse(message="Email verified successfully.")


@router.post("/resend-verification", response_model=MessageResponse)
async def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = AuthService(session)
    raw_token = await service.request_email_verification(payload.email)
    if raw_token:
        arq_pool = getattr(request.app.state, "arq_pool", None)
        try:
            enqueue_result = await enqueue_email_task(
                arq_pool=arq_pool,
                recipient=str(payload.email).lower(),
                subject="Verify your Ozones Core email address",
                body=f"Use this verification token: {raw_token}",
                idempotency_key=f"resend_verify:{str(payload.email).lower()}:{raw_token[:8]}",
            )
            enqueued = enqueue_result.get("status") == "enqueued"
        except Exception:
            enqueued = False
        # Keep the response identical for unknown, verified, and eligible accounts. Do not
        # claim that the email was queued or reveal whether a token was created.
        _ = enqueued
    return MessageResponse(
        message=(
            "If the account exists and is eligible, the verification request may be processed. "
            "Email delivery is not confirmed; please retry later if no message arrives."
        )
    )


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = AuthService(session)
    raw_token = await service.forgot_password(payload)
    if raw_token:
        arq_pool = getattr(request.app.state, "arq_pool", None)
        try:
            enqueue_result = await enqueue_email_task(
                arq_pool=arq_pool,
                recipient=str(payload.email).lower(),
                subject="Reset your Ozones Core password",
                body=f"Use this password reset token: {raw_token}",
                idempotency_key=f"reset_password:{str(payload.email).lower()}:{raw_token[:8]}",
            )
            enqueued = enqueue_result.get("status") == "enqueued"
        except Exception:
            enqueued = False
        # Keep the response identical whether or not the account exists. The message
        # deliberately does not claim that a queue operation or email delivery succeeded.
        _ = enqueued
    return MessageResponse(
        message=(
            "If the account exists, the password-reset request may be processed. "
            "Email delivery is not confirmed; please retry later if no message arrives."
        )
    )


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    payload: ResetPasswordRequest,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = AuthService(session)
    await service.reset_password(payload)
    return MessageResponse(message="Password updated and active sessions revoked.")


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    session_id: UUID = Depends(get_current_session_id),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = AuthService(session)
    await service.change_password(user, session_id, payload)
    return MessageResponse(message="Password changed and other sessions revoked.")
