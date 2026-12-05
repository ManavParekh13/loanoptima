from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.calculation import ComparisonOut, MetricsOut
from app.schemas.common import DISCLAIMER


class OptimizeRequest(BaseModel):
    monthly_budget: Decimal = Field(
        default=Decimal(0), ge=0, le=Decimal("1e10"), description="Extra cash per month available above the current EMI"
    )
    lump_sum_available: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1e12"))
    annual_lump_sum: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1e12"))
    prepayment_penalty_percent: Decimal | None = Field(
        default=None, ge=0, le=100, description="Defaults to the loan's penalty"
    )
    market_rate: Decimal | None = Field(default=None, ge=0, le=100)
    refinance_processing_fee_percent: Decimal = Field(default=Decimal("0.5"), ge=0, le=100)
    refinance_fixed_fees: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1e10"))
    foreclosure_penalty_percent: Decimal | None = Field(default=None, ge=0, le=100)
    liquidity_preference: Literal["low", "balanced", "high"] = "balanced"
    save_recommendation: bool = False


class RankedStrategyOut(BaseModel):
    rank: int | None
    name: str
    scenario_type: str
    parameters: dict[str, Any]
    feasible: bool
    score: float
    reasons: list[str]
    metrics: MetricsOut | None
    comparison: ComparisonOut | None


class OptimizeResponse(BaseModel):
    loan_id: uuid.UUID
    baseline: MetricsOut
    recommended: RankedStrategyOut
    ranked: list[RankedStrategyOut]
    infeasible: list[RankedStrategyOut]
    weights: dict[str, float]
    saved_scenario_id: uuid.UUID | None = None
    rationale: str
    disclaimer: str = DISCLAIMER
