from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import auth, health, loans, optimization, refinancing, scenarios
from app.core.config import Settings, get_settings
from app.core.errors import AppError, error_body
from app.core.logging import configure_logging, request_id_var
from app.core.middleware import MemoryCounter, RateLimitMiddleware, RedisCounter, RequestContextMiddleware
from app.engine.errors import EngineValidationError
from app.ml.predict import get_registry

log = logging.getLogger("loanoptima")

_HTTP_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    429: "RATE_LIMITED",
}


def _rid(request: Request) -> str | None:
    return getattr(request.state, "request_id", None) or request_id_var.get()


def _validation_payload(exc: RequestValidationError) -> tuple[str, str, str | None]:
    err = exc.errors()[0] if exc.errors() else {}
    etype = str(err.get("type", ""))
    code = etype if etype.isupper() else "VALIDATION_ERROR"
    message = str(err.get("msg", "Invalid request")).removeprefix("Value error, ")
    loc = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")]
    field = ".".join(loc) or None
    if code == "VALIDATION_ERROR" and field:
        message = f"{field}: {message}"
    return code, message, field


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        body = error_body(exc.code, exc.message, _rid(request), exc.field)
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.exception_handler(EngineValidationError)
    async def _engine_error(request: Request, exc: EngineValidationError) -> JSONResponse:
        return JSONResponse(status_code=400, content=error_body(exc.code, exc.message, _rid(request), exc.field))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        code, message, field = _validation_payload(exc)
        return JSONResponse(status_code=400, content=error_body(code, message, _rid(request), field))

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "HTTP_ERROR")
        message = exc.detail if isinstance(exc.detail, str) else code.replace("_", " ").title()
        body = error_body(code, message, _rid(request))
        return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", extra={"path": request.url.path})
        body = error_body("INTERNAL_ERROR", "An unexpected error occurred", _rid(request))
        return JSONResponse(status_code=500, content=body)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.validate_for_runtime()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        available = get_registry().is_available()
        log.info("startup", extra={"environment": settings.environment, "ml_model_available": available})
        yield

    app = FastAPI(
        title="LoanOptima API",
        version="1.0.0",
        description="Loan calculation & optimization engine. All money values are rounded ROUND_HALF_UP to 2 dp.",
        lifespan=lifespan,
        openapi_url=f"{settings.api_prefix}/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
    )
    register_error_handlers(app)

    # Order: last added runs first. CORS outermost so even 429s carry CORS headers.
    counter = RedisCounter.from_url(settings.redis_url) if settings.redis_url else MemoryCounter()
    app.add_middleware(
        RateLimitMiddleware,
        per_minute=settings.rate_limit_per_minute,
        auth_per_minute=settings.auth_rate_limit_per_minute,
        counter=counter,
    )
    app.add_middleware(RequestContextMiddleware, production=settings.environment == "production")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )

    for router in (health.router, auth.router, loans.router, scenarios.router, optimization.router, refinancing.router):
        app.include_router(router, prefix=settings.api_prefix)
    return app


app = create_app()
