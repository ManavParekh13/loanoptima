from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from app.schemas.common import DISCLAIMER, Money, Rate


class RefinanceRequest(BaseModel):
    market_rate: Decimal = Field(ge=0, le=100)
    new_tenure_months: int | None = Field(default=None, ge=1, le=1200)
    processing_fee_percent: Decimal = Field(default=Decimal("0.5"), ge=0, le=100)
    fixed_fees: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1e10"))
    foreclosure_penalty_percent: Decimal | None = Field(
        default=None, ge=0, le=100, description="Defaults to the loan's prepayment penalty"
    )
    finance_fees: bool = False


class DriverOut(BaseModel):
    feature: str
    label: str
    impact: float
    direction: str


class MLAssessment(BaseModel):
    available: bool
    opportunity_score: float | None = None
    opportunity_level: str | None = None
    confidence: str | None = None
    model_version: str | None = None
    model_type: str | None = None
    training_data: str | None = None
    drivers: list[DriverOut] = []
    note: str


class RefinanceResponse(BaseModel):
    loan_id: uuid.UUID
    prediction_id: uuid.UUID
    current_rate: Rate
    market_rate: Rate
    current_emi: Money
    new_emi: Money
    remaining_months: int
    new_tenure_months: int
    current_total_interest: Money
    new_total_interest: Money
    gross_interest_saving: Money
    processing_fee: Money
    fixed_fees: Money
    foreclosure_penalty: Money
    total_costs: Money
    upfront_costs: Money
    financed_costs: Money
    net_savings: Money
    breakeven_month: int | None
    worthwhile: bool
    recommendation: str
    ml: MLAssessment
    disclaimer: str = DISCLAIMER


class OutcomeIn(BaseModel):
    """What happened after an analysis. A realized saving is needed when the loan was refinanced."""

    refinanced: bool
    realized_net_savings: Decimal | None = Field(default=None, ge=-1_000_000_000_000, le=1_000_000_000_000)
    refinanced_on: date | None = None
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _consistent(self) -> OutcomeIn:
        if self.refinanced and self.realized_net_savings is None:
            raise PydanticCustomError(
                "INVALID_OUTCOME", "Enter the net saving you actually realized (negative if it cost you)"
            )
        if not self.refinanced and (self.realized_net_savings is not None or self.refinanced_on is not None):
            raise PydanticCustomError("INVALID_OUTCOME", "Savings and date apply only if the loan was refinanced")
        return self


class OutcomeOut(BaseModel):
    refinanced: bool
    refinanced_on: date | None
    realized_net_savings: Money | None
    notes: str | None
    worthwhile: bool | None  # label used for training; None when not refinanced (unknown counterfactual)
    recorded_at: datetime


class PredictionOut(BaseModel):
    prediction_id: uuid.UUID
    created_at: datetime
    current_rate: Rate
    market_rate: Rate
    net_savings: Money
    deterministic_worthwhile: bool
    opportunity_level: str
    model_version: str | None
    outcome: OutcomeOut | None
