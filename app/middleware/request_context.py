"""Request ID and Security Headers ASGI middleware."""

import time
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import request_id_ctx
from app.core.metrics import PROMETHEUS_AVAILABLE, REQUEST_COUNT, REQUEST_LATENCY


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-Id") or str(uuid4())
        token = request_id_ctx.set(req_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            duration = time.perf_counter() - start
            request_id_ctx.reset(token)

        response.headers["X-Request-Id"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"

        if PROMETHEUS_AVAILABLE and REQUEST_COUNT and REQUEST_LATENCY:
            REQUEST_COUNT.labels(
                method=request.method,
                path=request.url.path,
                status=str(response.status_code),
            ).inc()
            REQUEST_LATENCY.labels(method=request.method, path=request.url.path).observe(duration)

        return response
