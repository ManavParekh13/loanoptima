"""Inference + explanation for the refinancing opportunity model.

The model is an opportunity *ranker*. Its probability is reported alongside
- never instead of - the deterministic net-savings calculation.

Explanations are model-agnostic: for each feature we replace its value with
the training mean and measure how much the score moves. Drivers are reported
with human-readable values (e.g. "+1.6% rate gap", "₹38.4L balance").
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from app.core.config import get_settings
from app.ml.features import RefinanceFeatures, validate_feature_values
from app.ml.model_registry import LoadedModel, ModelRegistry

HIGH, MEDIUM = 0.7, 0.4


@dataclass(frozen=True)
class Driver:
    feature: str
    label: str
    impact: float  # change in opportunity score attributable to this feature
    direction: str  # "increases" | "decreases"


@dataclass(frozen=True)
class Prediction:
    opportunity_score: float
    opportunity_level: str
    confidence: str
    model_version: str
    model_type: str
    drivers: list[Driver]
    dataset: str


def inr_short(value: float) -> str:
    sign = "-" if value < 0 else ""
    v = abs(value)
    if v >= 1e7:
        return f"{sign}₹{v / 1e7:.2f}Cr"
    if v >= 1e5:
        return f"{sign}₹{v / 1e5:.1f}L"
    if v >= 1e3:
        return f"{sign}₹{v / 1e3:.0f}K"
    return f"{sign}₹{v:.0f}"


def describe(feature: str, value: float) -> str:
    match feature:
        case "rate_difference":
            return f"{value:+.2f}% rate gap"
        case "current_interest_rate":
            return f"current rate {value:.2f}%"
        case "market_interest_rate":
            return f"available rate {value:.2f}%"
        case "outstanding_principal":
            return f"{inr_short(value)} balance"
        case "remaining_months":
            return f"{value:.0f} months remaining"
        case "current_emi":
            return f"current EMI {inr_short(value)}"
        case "new_emi":
            return f"new EMI {inr_short(value)}"
        case "estimated_refinance_cost":
            return f"-{inr_short(value)} refinancing cost"
        case "estimated_interest_saving":
            return f"{inr_short(value)} gross interest saving"
    return f"{feature}={value:g}"


def level_for(score: float) -> str:
    return "HIGH" if score >= HIGH else "MEDIUM" if score >= MEDIUM else "LOW"


def confidence_for(score: float, in_range: bool) -> str:
    margin = abs(score - 0.5) * 2
    if not in_range:
        return "low"
    return "high" if margin >= 0.6 else "medium" if margin >= 0.3 else "low"


def _score(m: LoadedModel, row: np.ndarray) -> np.ndarray:
    return m.model.predict_proba(m.scaler.transform(row))[:, 1]


def predict(m: LoadedModel, feats: RefinanceFeatures, top_k: int = 4) -> Prediction:
    validate_feature_values(feats.values)
    order = m.features
    x = np.array([feats.vector(order)], dtype=float)
    score = float(np.clip(_score(m, x)[0], 0.0, 1.0))

    means = m.feature_config["training_means"]
    perturbed = np.repeat(x, len(order), axis=0)
    for i, name in enumerate(order):
        perturbed[i, i] = means[name]
    deltas = score - _score(m, perturbed)
    ranked = sorted(range(len(order)), key=lambda i: (-abs(deltas[i]), order[i]))
    drivers = [
        Driver(
            feature=order[i],
            label=describe(order[i], feats.values[order[i]]),
            impact=round(float(deltas[i]), 4),
            direction="increases" if deltas[i] >= 0 else "decreases",
        )
        for i in ranked[:top_k]
        if abs(deltas[i]) > 1e-4
    ]

    lo, hi = m.feature_config.get("training_min", {}), m.feature_config.get("training_max", {})
    in_range = all(lo.get(f, -np.inf) <= feats.values[f] <= hi.get(f, np.inf) for f in order)
    return Prediction(
        opportunity_score=round(score, 4),
        opportunity_level=level_for(score),
        confidence=confidence_for(score, in_range),
        model_version=m.version,
        model_type=m.metadata.get("selected_model", "unknown"),
        drivers=drivers,
        dataset=m.metadata.get("dataset", {}).get("type", "UNKNOWN"),
    )


@lru_cache
def get_registry() -> ModelRegistry:
    return ModelRegistry(get_settings().model_dir)
