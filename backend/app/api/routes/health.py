from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.db.database import SessionLocal
from app.ml.predict import get_registry

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness: the process is up and serving."""
    return {"status": "healthy"}


@router.get("/ready")
def ready() -> JSONResponse:
    """Readiness: dependencies reachable. ML is optional (degrades to deterministic-only)."""
    checks: dict[str, str] = {}
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001 - report, never raise from a probe
        checks["database"] = "unavailable"
    checks["ml_model"] = "ok" if get_registry().is_available() else "unavailable"
    ok = checks["database"] == "ok"
    return JSONResponse(status_code=200 if ok else 503, content={"status": "ready" if ok else "not_ready", **checks})
