from __future__ import annotations

import uuid

from fastapi import APIRouter, Query

from app.api.dependencies import DB, CurrentUser, OwnedLoan
from app.schemas.refinancing import OutcomeIn, OutcomeOut, PredictionOut, RefinanceRequest, RefinanceResponse
from app.services import refinancing_service

router = APIRouter(tags=["refinancing"])


@router.post("/loans/{loan_id}/refinancing-analysis", response_model=RefinanceResponse)
def refinancing_analysis(body: RefinanceRequest, loan: OwnedLoan, db: DB) -> RefinanceResponse:
    return refinancing_service.analyze(db, loan, body)


@router.get("/loans/{loan_id}/refinancing-analyses", response_model=list[PredictionOut])
def past_analyses(loan: OwnedLoan, db: DB, limit: int = Query(20, ge=1, le=100)) -> list[PredictionOut]:
    """Recent analyses for this loan, with any outcome recorded for them."""
    return refinancing_service.list_predictions(db, loan, limit)


@router.put("/refinancing-analyses/{prediction_id}/outcome", response_model=OutcomeOut)
def record_outcome(prediction_id: uuid.UUID, body: OutcomeIn, user: CurrentUser, db: DB) -> OutcomeOut:
    """Record what actually happened. Refinanced outcomes become real training examples."""
    pred = refinancing_service.get_owned_prediction(db, user.id, prediction_id)
    return refinancing_service.record_outcome(db, pred, body)
