from __future__ import annotations

from fastapi import APIRouter

from app.api.dependencies import DB, OwnedLoan
from app.schemas.optimization import OptimizeRequest, OptimizeResponse
from app.services import optimization_service

router = APIRouter(tags=["optimization"])


@router.post("/loans/{loan_id}/optimize", response_model=OptimizeResponse)
def optimize(loan: OwnedLoan, db: DB, body: OptimizeRequest | None = None) -> OptimizeResponse:
    return optimization_service.run(db, loan, body or OptimizeRequest())
