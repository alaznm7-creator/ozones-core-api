"""FastAPI application entrypoint for Ozones Core API."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.health import router as health_router
from app.config.settings import get_settings
from app.core.exceptions import AppError
from app.core.lifecycle import create_app_lifespan
from app.core.logging import configure_logging, request_id_ctx
from app.middleware.request_context import RequestContextMiddleware
from app.modules.admin.router import router as admin_router
from app.modules.analytics.router import router as analytics_router
from app.modules.api_keys.router import router as api_keys_router
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.billing.router import router as billing_router
from app.modules.files.router import router as files_router
from app.modules.ledger.router import router as ledger_router
from app.modules.notifications.router import router as notifications_router
from app.modules.organizations.router import router as organizations_router
from app.modules.rate_limiting.api_key_limits import create_api_key_limit_resolver
from app.modules.rate_limiting.limiter import RateLimitMiddleware
from app.modules.rbac.router import router as rbac_router
from app.modules.users.router import router as users_router
from app.modules.webhooks.router import router as webhooks_router


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(level=settings.LOG_LEVEL, log_format=settings.LOG_FORMAT)

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        docs_url="/docs" if settings.ENVIRONMENT != "production" else None,
        redoc_url="/redoc" if settings.ENVIRONMENT != "production" else None,
        openapi_url=f"{settings.API_V1_PREFIX}/openapi.json",
        lifespan=create_app_lifespan(settings.REDIS_URL),
    )

    # Default app state placeholders until lifespan startup initializes real clients.
    app.state.redis_client = None
    app.state.arq_pool = None

    rate_limit_resolver = create_api_key_limit_resolver(
        default_limit=settings.RATE_LIMIT_DEFAULT_PER_MINUTE
    )
    app.state.rate_limit_resolver = rate_limit_resolver

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        default_limit_per_minute=settings.RATE_LIMIT_DEFAULT_PER_MINUTE,
        enabled=settings.RATE_LIMIT_ENABLED,
        limit_resolver=rate_limit_resolver,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-API-Key",
            "X-Organization-Id",
            "Idempotency-Key",
            "X-Request-Id",
        ],
    )

    @app.exception_handler(AppError)
    async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "request_id": request_id_ctx.get(),
                    "details": exc.details,
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "An unexpected internal error occurred.",
                    "request_id": request_id_ctx.get(),
                    "details": {},
                }
            },
        )

    app.include_router(health_router, prefix=settings.API_V1_PREFIX)
    app.include_router(auth_router, prefix=settings.API_V1_PREFIX)
    app.include_router(users_router, prefix=settings.API_V1_PREFIX)
    app.include_router(organizations_router, prefix=settings.API_V1_PREFIX)
    app.include_router(rbac_router, prefix=settings.API_V1_PREFIX)
    app.include_router(billing_router, prefix=settings.API_V1_PREFIX)
    app.include_router(ledger_router, prefix=settings.API_V1_PREFIX)
    app.include_router(files_router, prefix=settings.API_V1_PREFIX)
    app.include_router(notifications_router, prefix=settings.API_V1_PREFIX)
    app.include_router(api_keys_router, prefix=settings.API_V1_PREFIX)
    app.include_router(webhooks_router, prefix=settings.API_V1_PREFIX)
    app.include_router(audit_router, prefix=settings.API_V1_PREFIX)
    app.include_router(admin_router, prefix=settings.API_V1_PREFIX)
    app.include_router(analytics_router, prefix=settings.API_V1_PREFIX)
    return app


app = create_app()
