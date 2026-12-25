"""Liveness, readiness, and Prometheus metrics endpoints."""

from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.core.metrics import generate_latest

router = APIRouter(tags=["Health & Observability"])


@router.get("/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


async def _resource_ping(resource: Any) -> bool:
    if resource is None:
        return False
    ping = getattr(resource, "ping", None)
    if not callable(ping):
        # ARQ Redis pools expose ping; a missing method is not readiness evidence.
        return False
    result = ping()
    if hasattr(result, "__await__"):
        result = await result
    return bool(result)


@router.get("/health/ready")
async def readiness(request: Request) -> JSONResponse:
    """Readiness is successful only while both runtime Redis connections are usable."""
    redis_client = getattr(request.app.state, "redis_client", None)
    arq_pool = getattr(request.app.state, "arq_pool", None)
    try:
        redis_ok = await _resource_ping(redis_client)
    except Exception:
        redis_ok = False
    try:
        arq_ok = await _resource_ping(arq_pool)
    except Exception:
        arq_ok = False

    ready = redis_ok and arq_ok
    payload = {
        "status": "ready" if ready else "not_ready",
        "dependencies": {
            "redis": "ok" if redis_ok else "unavailable",
            "arq": "ok" if arq_ok else "unavailable",
        },
    }
    return JSONResponse(status_code=200 if ready else 503, content=payload)


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type="text/plain; version=0.0.4")
