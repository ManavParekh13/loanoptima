"""EMI restructuring helpers: step-up EMI, tenure reduction, rate resets."""

from __future__ import annotations

from decimal import Decimal, localcontext

from app.engine.amortization import EmiChange, LoanTerms, RateChange, RateChangeMode
from app.engine.emi import calculate_emi
from app.engine.errors import EngineValidationError
from app.engine.money import ENGINE_CONTEXT, HUNDRED, ONE, ZERO, D

MAX_EMI_INCREASE_PERCENT = Decimal(500)


def emi_increase(percent: object, effective_period: int = 1) -> EmiChange:
    pct = D(percent)
    if pct <= ZERO or pct > MAX_EMI_INCREASE_PERCENT:
        raise EngineValidationError(
            "INVALID_SCENARIO_PARAMETER",
            f"EMI increase must be greater than 0% and at most {MAX_EMI_INCREASE_PERCENT}%",
            "percent",
        )
    with localcontext(ENGINE_CONTEXT):
        return EmiChange(period=effective_period, factor=ONE + pct / HUNDRED)


def emi_for_target_tenure(terms: LoanTerms, target_months: int) -> Decimal:
    if not terms.is_amortizing:
        raise EngineValidationError(
            "INVALID_SCENARIO_PARAMETER",
            "Tenure reduction applies to level-EMI loans; use a prepayment or EMI increase instead",
            "target_months",
        )
    if target_months < 1:
        raise EngineValidationError(
            "INVALID_SCENARIO_PARAMETER", "Target tenure must be at least one month", "target_months"
        )
    if target_months >= terms.months:
        raise EngineValidationError(
            "INVALID_SCENARIO_PARAMETER",
            f"Target tenure must be shorter than the remaining {terms.months} months",
            "target_months",
        )
    return calculate_emi(terms.principal, terms.annual_rate, target_months, terms.period_months)


def rate_reset(new_rate: object, effective_period: int = 1, mode: RateChangeMode = "keep_emi") -> RateChange:
    return RateChange(period=effective_period, annual_rate=D(new_rate), mode=mode)
