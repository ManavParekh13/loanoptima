"""Refinancing analysis: deterministic net savings + ML opportunity score.

Principle: ML assists, it does not decide. ``worthwhile`` comes only from the
deterministic engine; the ML score ranks how promising the opportunity looks
and explains why, and states what data it was trained on (from the model's
metadata). Recorded outcomes of past analyses feed the real-data retraining path.
"""

from __future__ import annotations

import logging
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, NotFoundError
from app.db.models import Loan, RefinancingOutcome, RefinancingPrediction
from app.engine.money import to_money
from app.engine.refinance import RefinanceOffer, analyze_refinance
from app.ml.features import FeatureError, features_from_analysis
from app.ml.labels import label_rule
from app.ml.model_registry import ModelUnavailableError
from app.ml.predict import Prediction, get_registry, predict
from app.schemas.refinancing import (
    DriverOut,
    MLAssessment,
    OutcomeIn,
    OutcomeOut,
    PredictionOut,
    RefinanceRequest,
    RefinanceResponse,
)
from app.services.loan_service import loan_terms
from app.utils.inr import format_inr

log = logging.getLogger(__name__)

ML_NOTE = (
    "Opportunity score from a model trained on SYNTHETIC data (no real borrower data). "
    "It ranks how promising refinancing looks; the deterministic net savings decide."
)


def ml_note(metadata: dict) -> str:
    """Say what the serving model was trained on - taken from its metadata, never assumed."""
    dataset = metadata.get("dataset", {})
    if dataset.get("type") == "REAL":
        return (
            f"Opportunity score from a model trained on {dataset.get('samples', 'an unknown number of')} recorded "
            f"real refinancing outcomes ({dataset.get('provenance', 'provenance not recorded')}). It ranks how "
            "promising refinancing looks; the deterministic net savings decide."
        )
    return ML_NOTE


def _recommendation(worthwhile: bool, net: Decimal, breakeven: int | None, pred: Prediction | None) -> str:
    if worthwhile:
        msg = f"Refinancing looks worth investigating: estimated net saving {format_inr(net)}"
        if breakeven:
            msg += f", costs recovered in about {breakeven} months"
        msg += "."
    elif net > 0:
        msg = (
            f"Small estimated net saving ({format_inr(net)}) - below the threshold where the "
            "effort and risk of switching are usually justified."
        )
    else:
        msg = "Refinancing is not expected to save money after fees and penalties."
    if pred is not None and (pred.opportunity_level == "HIGH") != worthwhile:
        msg += " The ML opportunity score disagrees; the deterministic calculation takes precedence."
    return msg


def analyze(db: Session, loan: Loan, req: RefinanceRequest) -> RefinanceResponse:
    terms = loan_terms(loan)
    offer = RefinanceOffer(
        new_rate=req.market_rate,
        new_tenure_months=req.new_tenure_months,
        processing_fee_percent=req.processing_fee_percent,
        fixed_fees=req.fixed_fees,
        foreclosure_penalty_percent=(
            req.foreclosure_penalty_percent
            if req.foreclosure_penalty_percent is not None
            else loan.prepayment_penalty_percent
        ),
        finance_fees=req.finance_fees,
    )
    a = analyze_refinance(terms, offer)
    worthwhile = bool(label_rule(a.net_savings, terms.principal))

    pred: Prediction | None = None
    snapshot: dict[str, float] | None = None
    feats = None
    try:
        feats = features_from_analysis(terms, offer, a, loan.property_value)
        snapshot = dict(feats.values)  # kept even if the model is down: a later outcome still becomes data
    except FeatureError as exc:
        log.warning("ml_features_invalid", extra={"reason": str(exc)})
    ml = MLAssessment(available=False, note="Model unavailable; deterministic analysis only.")
    try:
        if feats is None:
            raise FeatureError("features unavailable")
        model = get_registry().load()
        pred = predict(model, feats)
        ml = MLAssessment(
            available=True,
            opportunity_score=pred.opportunity_score,
            opportunity_level=pred.opportunity_level,
            confidence=pred.confidence,
            model_version=pred.model_version,
            model_type=pred.model_type,
            training_data=pred.dataset,
            drivers=[DriverOut(**d.__dict__) for d in pred.drivers],
            note=ml_note(model.metadata),
        )
    except (ModelUnavailableError, FeatureError, OSError) as exc:
        log.warning("ml_unavailable", extra={"reason": type(exc).__name__})

    record = RefinancingPrediction(
        loan_id=loan.id,
        current_rate=terms.annual_rate,
        market_rate=offer.new_rate,
        opportunity_score=Decimal(str(pred.opportunity_score)) if pred else None,
        opportunity_level=pred.opportunity_level if pred else "UNAVAILABLE",
        estimated_savings=to_money(a.gross_interest_saving),
        net_savings=to_money(a.net_savings),
        deterministic_worthwhile=worthwhile,
        confidence=pred.confidence if pred else "none",
        model_version=pred.model_version if pred else None,
        features_json=snapshot,
    )
    db.add(record)
    db.commit()

    return RefinanceResponse(
        loan_id=loan.id,
        prediction_id=record.id,
        current_rate=terms.annual_rate,
        market_rate=offer.new_rate,
        current_emi=to_money(a.current.initial_emi),
        new_emi=to_money(a.refinanced.initial_emi),
        remaining_months=terms.months,
        new_tenure_months=a.new_terms.months,
        current_total_interest=to_money(a.current.total_interest),
        new_total_interest=to_money(a.refinanced.total_interest),
        gross_interest_saving=to_money(a.gross_interest_saving),
        processing_fee=to_money(a.processing_fee),
        fixed_fees=to_money(a.fixed_fees),
        foreclosure_penalty=to_money(a.foreclosure_penalty),
        total_costs=to_money(a.total_costs),
        upfront_costs=to_money(a.upfront_costs),
        financed_costs=to_money(a.financed_costs),
        net_savings=to_money(a.net_savings),
        breakeven_month=a.breakeven_month,
        worthwhile=worthwhile,
        recommendation=_recommendation(worthwhile, a.net_savings, a.breakeven_month, pred),
        ml=ml,
    )


# --------------------------------------------------------------------------- outcomes


def get_owned_prediction(db: Session, user_id: uuid.UUID, prediction_id: uuid.UUID) -> RefinancingPrediction:
    pred = db.get(RefinancingPrediction, prediction_id)
    if pred is None:
        raise NotFoundError("Refinancing analysis not found", code="PREDICTION_NOT_FOUND")
    loan = db.get(Loan, pred.loan_id)
    if loan is None or loan.user_id != user_id:
        raise ForbiddenError("You do not have access to this analysis", code="PREDICTION_FORBIDDEN")
    return pred


def outcome_label(pred: RefinancingPrediction, outcome: RefinancingOutcome) -> bool | None:
    """Same rule as the synthetic labels, applied to what was actually realized."""
    if not outcome.refinanced or outcome.realized_net_savings is None:
        return None
    outstanding = Decimal(str((pred.features_json or {}).get("outstanding_principal", 0)))
    return bool(label_rule(outcome.realized_net_savings, outstanding))


def outcome_out(pred: RefinancingPrediction) -> OutcomeOut | None:
    o = pred.outcome
    if o is None:
        return None
    return OutcomeOut(
        refinanced=o.refinanced,
        refinanced_on=o.refinanced_on,
        realized_net_savings=o.realized_net_savings,
        notes=o.notes,
        worthwhile=outcome_label(pred, o),
        recorded_at=o.updated_at,
    )


def record_outcome(db: Session, pred: RefinancingPrediction, body: OutcomeIn) -> OutcomeOut:
    outcome = pred.outcome or RefinancingOutcome(prediction_id=pred.id)
    outcome.refinanced = body.refinanced
    outcome.refinanced_on = body.refinanced_on
    outcome.realized_net_savings = body.realized_net_savings
    outcome.notes = body.notes
    db.add(outcome)
    db.commit()
    db.refresh(pred)
    result = outcome_out(pred)
    if result is None:  # just written
        raise RuntimeError("outcome missing after commit")
    return result


def list_predictions(db: Session, loan: Loan, limit: int = 20) -> list[PredictionOut]:
    rows = db.scalars(
        select(RefinancingPrediction)
        .where(RefinancingPrediction.loan_id == loan.id)
        .order_by(RefinancingPrediction.created_at.desc())
        .limit(limit)
    ).all()
    return [
        PredictionOut(
            prediction_id=p.id,
            created_at=p.created_at,
            current_rate=p.current_rate,
            market_rate=p.market_rate,
            net_savings=p.net_savings,
            deterministic_worthwhile=p.deterministic_worthwhile,
            opportunity_level=p.opportunity_level,
            model_version=p.model_version,
            outcome=outcome_out(p),
        )
        for p in rows
    ]
