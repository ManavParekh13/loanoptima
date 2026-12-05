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


class MemoryCounter:
    """Fixed-window counters in this process. Fine for one worker; each worker counts separately."""

    def __init__(self) -> None:
        self._hits: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()
        self._window = 0

    async def hit(self, key: str, window: int, ttl: int) -> int:
        with self._lock:
            if window != self._window:
                self._hits = defaultdict(int)
                self._window = window
            self._hits[key] += 1
            return self._hits[key]


class RedisCounter:
    """Fixed-window counters in Redis, shared by every worker and replica.

    One INCR + EXPIRE round trip per request. If Redis is unreachable the
    limiter falls back to in-process counting rather than failing requests,
    and logs once per minute so the outage is visible.
    """

    def __init__(self, client, fallback: MemoryCounter | None = None) -> None:
        self.client = client
        self.fallback = fallback or MemoryCounter()
        self._last_warning = 0.0

    @classmethod
    def from_url(cls, url: str) -> RedisCounter:
        import redis.asyncio as redis

        return cls(redis.from_url(url, socket_timeout=0.25, socket_connect_timeout=0.25))

    async def hit(self, key: str, window: int, ttl: int) -> int:
        try:
            async with self.client.pipeline(transaction=False) as pipe:
                pipe.incr(key)
                pipe.expire(key, ttl)
                count, _ = await pipe.execute()
            return int(count)
        except Exception as exc:  # noqa: BLE001 - any Redis failure degrades to local counting
            now = time.monotonic()
            if now - self._last_warning > 60:
                self._last_warning = now
                log.warning("rate limiter: Redis unavailable, using in-process counters", extra={"error": str(exc)})
            return await self.fallback.hit(key, window, ttl)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed-window limiter per client IP, with a tighter budget for auth endpoints.

    Counters live in Redis when REDIS_URL is set (shared across workers and
    replicas), otherwise in process.
    """

    def __init__(self, app, per_minute: int, auth_per_minute: int = 20, counter=None) -> None:
        super().__init__(app)
        self.per_minute = per_minute
        self.auth_per_minute = auth_per_minute
        self.counter = counter or MemoryCounter()

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if self.per_minute <= 0 or path in _UNLIMITED or request.method == "OPTIONS":
            return await call_next(request)
        is_auth = path.startswith("/api/v1/auth/") and request.method == "POST"
        bucket, limit = ("auth", self.auth_per_minute) if is_auth else ("api", self.per_minute)
        client = request.client.host if request.client else "unknown"
        now = time.time()
        window = int(now // 60)
        count = await self.counter.hit(f"loanoptima:rl:{bucket}:{client}:{window}", window, 70)
        if count > limit:
            retry = 60 - int(now % 60)
            rid = getattr(request.state, "request_id", None)
            return JSONResponse(
                status_code=429,
                content=error_body("RATE_LIMITED", "Too many requests; slow down", rid),
                headers={"Retry-After": str(retry)},
            )
        return await call_next(request)
