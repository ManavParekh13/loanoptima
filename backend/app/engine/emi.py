"""EMI formulas.

Installments fall every ``period_months`` months (1 monthly, 3 quarterly,
6 half-yearly, 12 yearly). Tenures stay in months everywhere; the formulas work
in installments:

r   = annual_interest_rate / 100 * period_months / 12      (rate per installment)
n   = months / period_months                               (number of installments)
EMI = P * r * (1 + r)^n / ((1 + r)^n - 1)
EMI = P / n                                                when r == 0

Step-up loans raise the installment by g = 1 + step_up_percent/100 every 12
months. The first installment E solves P = E * sum_k g^(y_k) * v^k, where
v = 1/(1+r) and y_k counts the step-ups before installment k.
"""

from __future__ import annotations

from decimal import Decimal, localcontext

from app.engine.errors import EngineValidationError
from app.engine.money import ENGINE_CONTEXT, HUNDRED, ONE, TWELVE, ZERO, D

MAX_TENURE_MONTHS = 1200  # 100 years: generous upper bound that still rejects nonsense
MAX_ANNUAL_RATE = Decimal(100)
PERIOD_MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 12}


def validate_core_inputs(principal: Decimal, annual_rate: Decimal, months: int) -> None:
    if principal <= ZERO:
        raise EngineValidationError("INVALID_LOAN_PARAMETER", "Principal must be greater than zero", "principal")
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
        raise EngineValidationError("INVALID_LOAN_PARAMETER", "Tenure must be at least one month", "tenure_months")
    if months > MAX_TENURE_MONTHS:
        raise EngineValidationError(
            "INVALID_LOAN_PARAMETER",
            f"Tenure must not exceed {MAX_TENURE_MONTHS} months",
            "tenure_months",
        )


def monthly_rate(annual_rate_percent: Decimal) -> Decimal:
    with localcontext(ENGINE_CONTEXT):
        return D(annual_rate_percent) / TWELVE / HUNDRED


def periodic_rate(annual_rate_percent: Decimal, period_months: int = 1) -> Decimal:
    with localcontext(ENGINE_CONTEXT):
        return D(annual_rate_percent) * Decimal(period_months) / TWELVE / HUNDRED


def installments_for(months: int, period_months: int, field: str = "tenure_months") -> int:
    if period_months not in PERIOD_MONTHS.values():
        raise EngineValidationError(
            "INVALID_LOAN_PARAMETER", "EMI frequency must be monthly, quarterly, half-yearly or yearly", "emi_frequency"
        )
    if months % period_months:
        raise EngineValidationError(
            "INVALID_LOAN_PARAMETER",
            f"Tenure of {months} months is not a whole number of {period_months}-month installments",
            field,
        )
    return months // period_months


def calculate_emi(principal: object, annual_rate_percent: object, months: int, period_months: int = 1) -> Decimal:
    """Return the unrounded installment (full engine precision)."""
    p = D(principal)
    rate = D(annual_rate_percent)
    validate_core_inputs(p, rate, months)
    n = installments_for(months, period_months)
    with localcontext(ENGINE_CONTEXT):
        r = periodic_rate(rate, period_months)
        if r == ZERO:
            return p / Decimal(n)
        growth = (ONE + r) ** n
        return p * r * growth / (growth - ONE)


def step_ups_before(installment: int, period_months: int, offset_months: int) -> int:
    """How many annual step-ups have happened by installment ``installment`` (1-based)."""
    return (offset_months + (installment - 1) * period_months) // 12


def calculate_step_up_emi(
    principal: object,
    annual_rate_percent: object,
    months: int,
    step_up_percent: object,
    period_months: int = 1,
    offset_months: int = 0,
) -> Decimal:
    """First installment of a loan whose installment grows ``step_up_percent`` every 12 months.

    ``offset_months`` is how far into the current step-up year the loan is (0-11),
    so a loan in progress steps up on its own anniversaries.
    """
    p = D(principal)
    rate = D(annual_rate_percent)
    validate_core_inputs(p, rate, months)
    n = installments_for(months, period_months)
    with localcontext(ENGINE_CONTEXT):
        g = ONE + D(step_up_percent) / HUNDRED
        v = ONE / (ONE + periodic_rate(rate, period_months))
        factor = ZERO
        discount = ONE
        for k in range(1, n + 1):
            discount *= v
            factor += g ** step_ups_before(k, period_months, offset_months) * discount
        return p / factor
