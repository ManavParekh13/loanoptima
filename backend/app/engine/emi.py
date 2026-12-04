"""EMI formula.

    r   = annual_interest_rate / 12 / 100
    EMI = P * r * (1 + r)^n / ((1 + r)^n - 1)
    EMI = P / n                                   when r == 0
"""

from __future__ import annotations

from decimal import Decimal, localcontext

from app.engine.errors import EngineValidationError
from app.engine.money import D, ENGINE_CONTEXT, HUNDRED, ONE, TWELVE, ZERO

MAX_TENURE_MONTHS = 1200  # 100 years: generous upper bound that still rejects nonsense
MAX_ANNUAL_RATE = Decimal(100)


def validate_core_inputs(principal: Decimal, annual_rate: Decimal, months: int) -> None:
    if principal <= ZERO:
        raise EngineValidationError(
            "INVALID_LOAN_PARAMETER", "Principal must be greater than zero", "principal"
        )
    if annual_rate < ZERO:
        raise EngineValidationError(
            "INVALID_LOAN_PARAMETER",
            "Interest rate must be greater than or equal to zero",
            "annual_interest_rate",
        )
    if annual_rate > MAX_ANNUAL_RATE:
        raise EngineValidationError(
            "INVALID_LOAN_PARAMETER", "Interest rate must not exceed 100%", "annual_interest_rate"
        )
    if not isinstance(months, int) or isinstance(months, bool) or months < 1:
        raise EngineValidationError(
            "INVALID_LOAN_PARAMETER", "Tenure must be at least one month", "tenure_months"
        )
    if months > MAX_TENURE_MONTHS:
        raise EngineValidationError(
            "INVALID_LOAN_PARAMETER",
            f"Tenure must not exceed {MAX_TENURE_MONTHS} months",
            "tenure_months",
        )


def monthly_rate(annual_rate_percent: Decimal) -> Decimal:
    with localcontext(ENGINE_CONTEXT):
        return D(annual_rate_percent) / TWELVE / HUNDRED


def calculate_emi(principal: object, annual_rate_percent: object, months: int) -> Decimal:
    """Return the unrounded EMI (full engine precision)."""
    p = D(principal)
    rate = D(annual_rate_percent)
    validate_core_inputs(p, rate, months)
    with localcontext(ENGINE_CONTEXT):
        r = monthly_rate(rate)
        if r == ZERO:
            return p / Decimal(months)
        growth = (ONE + r) ** months
        return p * r * growth / (growth - ONE)
