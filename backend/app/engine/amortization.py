"""Month-by-month amortization engine.

``generate_schedule`` is the single loop every scenario runs through. It is a
pure function: no I/O, no clock, no randomness. Identical inputs always give
identical outputs.

Per period:
    interest            = opening_balance * r
    principal_component = emi - interest              (capped at the balance)
    prepayment          = min(planned, balance left after the installment)
    closing_balance     = opening_balance - principal_component - prepayment
    total_payment       = interest + principal_component + prepayment
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, localcontext
from typing import Literal

from app.engine.emi import MAX_TENURE_MONTHS, calculate_emi, monthly_rate, validate_core_inputs
from app.engine.errors import EngineValidationError
from app.engine.money import (
    D,
    ENGINE_CONTEXT,
    ONE,
    SETTLEMENT_TOLERANCE,
    ZERO,
    to_money,
)
from app.engine.prepayment import PrepaymentPlan
from app.utils.dates import add_months

RateChangeMode = Literal["keep_emi", "keep_tenure"]


@dataclass(frozen=True)
class LoanTerms:
    """The state a schedule is generated from.

    For a new loan this is (principal, rate, tenure). For a loan in progress
    it is (outstanding principal, rate, remaining months) and
    ``first_payment_date`` is the next due date.
    """

    principal: Decimal
    annual_rate: Decimal
    months: int
    first_payment_date: date | None = None
    emi: Decimal | None = None  # contractual EMI; computed when absent

    def __post_init__(self) -> None:
        object.__setattr__(self, "principal", D(self.principal))
        object.__setattr__(self, "annual_rate", D(self.annual_rate))
        if self.emi is not None:
            object.__setattr__(self, "emi", D(self.emi))
        validate_core_inputs(self.principal, self.annual_rate, self.months)
        if self.emi is not None and self.emi <= ZERO:
            raise EngineValidationError("INVALID_LOAN_PARAMETER", "EMI must be greater than zero", "emi")

    def resolved_emi(self) -> Decimal:
        return self.emi if self.emi is not None else calculate_emi(self.principal, self.annual_rate, self.months)


@dataclass(frozen=True)
class RateChange:
    """Rate reset effective from ``period`` (inclusive).

    keep_emi    - EMI is unchanged; tenure stretches or shrinks.
    keep_tenure - EMI is recomputed so the loan ends on its planned date.
    """

    period: int
    annual_rate: Decimal
    mode: RateChangeMode = "keep_emi"

    def __post_init__(self) -> None:
        object.__setattr__(self, "annual_rate", D(self.annual_rate))
        if self.period < 1:
            raise EngineValidationError("INVALID_RATE_CHANGE", "Rate change period must be at least 1", "period")
        if self.annual_rate < ZERO:
            raise EngineValidationError(
                "INVALID_RATE_CHANGE", "Interest rate must be greater than or equal to zero", "new_rate"
            )
        if self.mode not in ("keep_emi", "keep_tenure"):
            raise EngineValidationError("INVALID_RATE_CHANGE", "mode must be keep_emi or keep_tenure", "mode")


@dataclass(frozen=True)
class EmiChange:
    """Multiply the EMI by ``factor`` from ``period`` onward (step-up EMI)."""

    period: int
    factor: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "factor", D(self.factor))
        if self.period < 1:
            raise EngineValidationError("INVALID_EMI_CHANGE", "EMI change period must be at least 1", "period")
        if self.factor <= ZERO:
            raise EngineValidationError("INVALID_EMI_CHANGE", "EMI factor must be positive", "factor")


@dataclass(frozen=True)
class Installment:
    period: int
    payment_date: date | None
    opening_balance: Decimal
    emi: Decimal
    interest_component: Decimal
    principal_component: Decimal
    prepayment: Decimal
    total_payment: Decimal
    closing_balance: Decimal
    cumulative_interest: Decimal
    cumulative_principal: Decimal
    annual_rate: Decimal

    def rounded(self) -> dict[str, object]:
        return {
            "period": self.period,
            "payment_date": self.payment_date,
            "opening_balance": to_money(self.opening_balance),
            "emi": to_money(self.emi),
            "interest_component": to_money(self.interest_component),
            "principal_component": to_money(self.principal_component),
            "prepayment": to_money(self.prepayment),
            "total_payment": to_money(self.total_payment),
            "closing_balance": to_money(self.closing_balance),
            "cumulative_interest": to_money(self.cumulative_interest),
            "cumulative_principal": to_money(self.cumulative_principal),
        }


@dataclass(frozen=True)
class Schedule:
    installments: tuple[Installment, ...]
    initial_emi: Decimal
    principal: Decimal
    total_interest: Decimal
    total_principal: Decimal
    total_prepayment: Decimal
    total_payment: Decimal
    max_emi: Decimal
    extra: dict[str, Decimal] = field(default_factory=dict)

    @property
    def months(self) -> int:
        return len(self.installments)

    @property
    def final_balance(self) -> Decimal:
        return self.installments[-1].closing_balance if self.installments else self.principal


def generate_schedule(
    terms: LoanTerms,
    *,
    prepayments: PrepaymentPlan | None = None,
    emi_override: Decimal | None = None,
    rate_changes: Sequence[RateChange] = (),
    emi_changes: Sequence[EmiChange] = (),
    max_periods: int = MAX_TENURE_MONTHS,
) -> Schedule:
    with localcontext(ENGINE_CONTEXT):
        return _generate(terms, prepayments, emi_override, rate_changes, emi_changes, max_periods)


def _index_unique(items: Iterable[RateChange] | Iterable[EmiChange], code: str) -> dict:
    out: dict = {}
    for item in items:
        if item.period in out:
            raise EngineValidationError(code, f"Duplicate change at period {item.period}", "period")
        out[item.period] = item
    return out


def _generate(
    terms: LoanTerms,
    prepayments: PrepaymentPlan | None,
    emi_override: Decimal | None,
    rate_changes: Sequence[RateChange],
    emi_changes: Sequence[EmiChange],
    max_periods: int,
) -> Schedule:
    rate_by_period: dict[int, RateChange] = _index_unique(rate_changes, "INVALID_RATE_CHANGE")
    emi_by_period: dict[int, EmiChange] = _index_unique(emi_changes, "INVALID_EMI_CHANGE")

    balance = terms.principal
    annual_rate = terms.annual_rate
    r = monthly_rate(annual_rate)
    emi = D(emi_override) if emi_override is not None else terms.resolved_emi()
    if emi <= ZERO:
        raise EngineValidationError("INVALID_LOAN_PARAMETER", "EMI must be greater than zero", "emi")
    initial_emi = emi
    max_emi = emi

    cumulative_interest = ZERO
    cumulative_principal = ZERO
    total_prepayment = ZERO
    total_payment = ZERO
    installments: list[Installment] = []
    period = 0

    while balance > ZERO:
        period += 1
        if period > max_periods:
            raise EngineValidationError(
                "SCHEDULE_DOES_NOT_CONVERGE",
                f"Loan is not repaid within {max_periods} months under these terms",
            )

        change = rate_by_period.get(period)
        if change is not None:
            annual_rate = change.annual_rate
            r = monthly_rate(annual_rate)
            if change.mode == "keep_tenure":
                remaining = max(terms.months - period + 1, 1)
                emi = calculate_emi(balance, annual_rate, remaining)
        step = emi_by_period.get(period)
        if step is not None:
            emi = emi * step.factor
        max_emi = max(max_emi, emi)

        payment_date = (
            add_months(terms.first_payment_date, period - 1) if terms.first_payment_date else None
        )
        opening = balance
        interest = opening * r
        payoff = opening + interest

        if payoff <= emi + SETTLEMENT_TOLERANCE:
            principal_part = opening
        else:
            if emi <= interest:
                raise EngineValidationError(
                    "NEGATIVE_AMORTIZATION",
                    "EMI does not cover the monthly interest; the balance would never decrease",
                    "emi",
                )
            principal_part = emi - interest

        after_installment = opening - principal_part
        planned = prepayments.amount_for(period, payment_date) if prepayments is not None else ZERO
        if planned < ZERO:
            raise EngineValidationError("INVALID_PREPAYMENT", "Prepayment must not be negative", "amount")
        prepay = min(planned, after_installment)
        closing = after_installment - prepay
        if closing <= SETTLEMENT_TOLERANCE:
            # Sub-paisa residue from full-precision arithmetic is settled in this period.
            if prepay > ZERO:
                prepay += closing
            else:
                principal_part += closing
            closing = ZERO

        paid = interest + principal_part + prepay
        cumulative_interest += interest
        cumulative_principal += principal_part + prepay
        total_prepayment += prepay
        total_payment += paid

        installments.append(
            Installment(
                period=period,
                payment_date=payment_date,
                opening_balance=opening,
                emi=emi,
                interest_component=interest,
                principal_component=principal_part,
                prepayment=prepay,
                total_payment=paid,
                closing_balance=closing,
                cumulative_interest=cumulative_interest,
                cumulative_principal=cumulative_principal,
                annual_rate=annual_rate,
            )
        )
        balance = closing

    return Schedule(
        installments=tuple(installments),
        initial_emi=initial_emi,
        principal=terms.principal,
        total_interest=cumulative_interest,
        total_principal=cumulative_principal,
        total_prepayment=total_prepayment,
        total_payment=total_payment,
        max_emi=max_emi,
    )


def growth_factor(annual_rate: Decimal, months: int) -> Decimal:
    """(1 + r)^n - exposed for documentation/tests."""
    with localcontext(ENGINE_CONTEXT):
        return (ONE + monthly_rate(annual_rate)) ** months
