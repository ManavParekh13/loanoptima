"""HTTP middleware: request IDs, structured access logs, security headers, rate limiting."""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from collections import defaultdict

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.errors import error_body
from app.core.logging import request_id_var

log = logging.getLogger("loanoptima.access")

_RID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DOCS = ("/docs", "/redoc", "/openapi.json")
_UNLIMITED = ("/api/v1/health", "/api/v1/ready")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns a request ID, logs one structured line per request, sets security headers."""

    def __init__(self, app, production: bool = False) -> None:
        super().__init__(app)
        self.production = production

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if _RID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        request.state.request_id = rid
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            duration = (time.perf_counter() - start) * 1000
            route = request.scope.get("route")
            log.info(
                "request",
                extra={
                    "endpoint": getattr(route, "path", request.url.path),
                    "method": request.method,
                    "status_code": status,
                    "duration_ms": round(duration, 2),
                    "user_id": getattr(request.state, "user_id", None),
                },
            )
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Response-Time-ms"] = f"{duration:.2f}"
        self._security_headers(request, response)
        return response

    def _security_headers(self, request: Request, response: Response) -> None:
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if not request.url.path.startswith(_DOCS):
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            h.setdefault("Cache-Control", "no-store")
        if self.production:
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed-window limiter per client IP (and a tighter one for auth endpoints).

    In-process only: with several workers each enforces its own window. A shared
    store (Redis) is deferred until profiling/production needs justify it.
    """

    def __init__(self, app, per_minute: int, auth_per_minute: int = 20) -> None:
        super().__init__(app)
        self.per_minute = per_minute
        self.auth_per_minute = auth_per_minute
        self._hits: dict[tuple[str, str, int], int] = defaultdict(int)
        self._lock = threading.Lock()
        self._last_sweep = 0

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if self.per_minute <= 0 or path in _UNLIMITED or request.method == "OPTIONS":
            return await call_next(request)
        is_auth = path.startswith("/api/v1/auth/") and request.method == "POST"
        bucket, limit = ("auth", self.auth_per_minute) if is_auth else ("api", self.per_minute)
        client = request.client.host if request.client else "unknown"
        window = int(time.time() // 60)
        with self._lock:
            if window != self._last_sweep:
                self._hits = defaultdict(int, {k: v for k, v in self._hits.items() if k[2] == window})
                self._last_sweep = window
            key = (client, bucket, window)
            self._hits[key] += 1
            count = self._hits[key]
        if count > limit:
            retry = 60 - int(time.time() % 60)
            rid = getattr(request.state, "request_id", None)
            return JSONResponse(
                status_code=429,
                content=error_body("RATE_LIMITED", "Too many requests; slow down", rid),
                headers={"Retry-After": str(retry)},
            )
        return await call_next(request)
