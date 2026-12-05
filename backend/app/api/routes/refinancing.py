from __future__ import annotations

from fastapi import APIRouter

from app.api.dependencies import DB, OwnedLoan
from app.schemas.refinancing import RefinanceRequest, RefinanceResponse
from app.services import refinancing_service

router = APIRouter(tags=["refinancing"])


@router.post("/loans/{loan_id}/refinancing-analysis", response_model=RefinanceResponse)
def refinancing_analysis(body: RefinanceRequest, loan: OwnedLoan, db: DB) -> RefinanceResponse:
    return refinancing_service.analyze(db, loan, body)
