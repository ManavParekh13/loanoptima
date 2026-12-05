"""Refinancing analysis: deterministic net savings + ML opportunity score.

Principle: ML assists, it does not decide. ``worthwhile`` comes only from the
deterministic engine; the ML score ranks how promising the opportunity looks
and explains why, and is labelled as trained on synthetic data.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from sqlalchemy.orm import Session

from app.db.models import Loan, RefinancingPrediction
from app.engine.money import to_money
from app.engine.refinance import RefinanceOffer, analyze_refinance
from app.ml.features import FeatureError, features_from_analysis
from app.ml.labels import label_rule
from app.ml.model_registry import ModelUnavailableError
from app.ml.predict import Prediction, get_registry, predict
from app.schemas.refinancing import DriverOut, MLAssessment, RefinanceRequest, RefinanceResponse
from app.services.loan_service import loan_terms
from app.utils.inr import format_inr

log = logging.getLogger(__name__)

ML_NOTE = (
    "Opportunity score from a model trained on SYNTHETIC data (no real borrower data). "
    "It ranks how promising refinancing looks; the deterministic net savings decide."
)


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
    ml = MLAssessment(available=False, note="Model unavailable; deterministic analysis only.")
    try:
        model = get_registry().load()
        feats = features_from_analysis(terms, offer, a, loan.property_value)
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
            note=ML_NOTE,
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
