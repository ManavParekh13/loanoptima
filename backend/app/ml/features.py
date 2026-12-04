"""Feature pipeline for the refinancing opportunity model.

Features (spec section 8). ``loan_to_value_ratio`` is collected when the
borrower supplies a property value, but it is NOT a model input: we have no
reliable data to learn it from ("additional features introduced only when
reliable data exists").

estimated_interest_saving and new_emi are computed by the deterministic
engine, so the model ranks opportunities on top of real arithmetic rather than
guessing at it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

from app.engine.amortization import LoanTerms
from app.engine.refinance import RefinanceOffer, analyze_refinance

MODEL_FEATURES: tuple[str, ...] = (
    "current_interest_rate",
    "market_interest_rate",
    "rate_difference",
    "outstanding_principal",
    "remaining_months",
    "current_emi",
    "new_emi",
    "estimated_refinance_cost",
    "estimated_interest_saving",
)
OPTIONAL_FEATURES: tuple[str, ...] = ("loan_to_value_ratio",)


class FeatureError(ValueError):
    pass


@dataclass(frozen=True)
class RefinanceFeatures:
    values: dict[str, float]
    loan_to_value_ratio: float | None

    def vector(self, order: tuple[str, ...] | list[str] = MODEL_FEATURES) -> list[float]:
        return [self.values[name] for name in order]


def build_features(
    terms: LoanTerms,
    offer: RefinanceOffer,
    property_value: Decimal | None = None,
) -> RefinanceFeatures:
    """Engine-backed features for one (loan, market offer) pair."""
    analysis = analyze_refinance(terms, offer)
    return features_from_analysis(terms, offer, analysis, property_value)


def features_from_analysis(terms, offer, analysis, property_value: Decimal | None = None) -> RefinanceFeatures:
    values = {
        "current_interest_rate": float(terms.annual_rate),
        "market_interest_rate": float(offer.new_rate),
        "rate_difference": float(terms.annual_rate - offer.new_rate),
        "outstanding_principal": float(terms.principal),
        "remaining_months": float(terms.months),
        "current_emi": float(analysis.current.initial_emi),
        "new_emi": float(analysis.refinanced.initial_emi),
        "estimated_refinance_cost": float(analysis.total_costs),
        "estimated_interest_saving": float(analysis.gross_interest_saving),
    }
    validate_feature_values(values)
    ltv = None
    if property_value is not None and property_value > 0:
        ltv = float(terms.principal / property_value)
    return RefinanceFeatures(values=values, loan_to_value_ratio=ltv)


def validate_feature_values(values: dict[str, float]) -> None:
    missing = [f for f in MODEL_FEATURES if f not in values or values[f] is None]
    if missing:
        raise FeatureError(f"missing features: {', '.join(missing)}")
    bad = [f for f in MODEL_FEATURES if not math.isfinite(float(values[f]))]
    if bad:
        raise FeatureError(f"non-finite features: {', '.join(bad)}")
    for name in (
        "current_interest_rate",
        "market_interest_rate",
        "outstanding_principal",
        "remaining_months",
        "current_emi",
        "new_emi",
        "estimated_refinance_cost",
    ):
        if values[name] < 0:
            raise FeatureError(f"{name} must not be negative")
