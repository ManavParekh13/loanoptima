from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel

from app.schemas.common import Money


class InstallmentOut(BaseModel):
    period: int
    payment_date: date | None
    opening_balance: Money
    emi: Money
    interest_component: Money
    principal_component: Money
    prepayment: Money
    total_payment: Money
    closing_balance: Money
    cumulative_interest: Money
    cumulative_principal: Money


class MetricsOut(BaseModel):
    emi: Money
    max_emi: Money
    total_interest: Money
    total_principal: Money
    total_prepayment: Money
    total_payment: Money
    upfront_costs: Money
    prepayment_penalties: Money
    total_cash_outflow: Money
    months_to_completion: int
    monthly_cash_requirement: Money
    largest_lump_sum: Money
    completion_date: date | None


class ComparisonOut(BaseModel):
    interest_saved: Money
    principal_saved: Money
    tenure_reduction: int
    cash_outflow_saved: Money
    net_savings: Money
    extra_monthly_cash: Money


class CalculationOut(BaseModel):
    calculation_id: uuid.UUID
    scenario_id: uuid.UUID
    loan_id: uuid.UUID
    engine_version: str
    cached: bool
    metrics: MetricsOut
    next_payment_date: date | None


class AmortizationOut(BaseModel):
    loan_id: uuid.UUID
    calculation_id: uuid.UUID
    metrics: MetricsOut
    entries: list[InstallmentOut]
