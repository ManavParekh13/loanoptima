"""Amortization engine.

``generate_schedule`` is the single loop every scenario runs through. It is a
pure function: no I/O, no clock, no randomness. Identical inputs always give
identical outputs.

The loop runs once per installment. An installment covers ``period_months``
months (1 monthly, 3 quarterly, 6 half-yearly, 12 yearly). Everything outside
the engine - tenures, lever periods, metrics - stays in months: a prepayment or
rate change in month m applies to the installment covering m, and a monthly
prepayment of X becomes X * period_months per quarterly installment.

Contractual features of the loan itself live on ``LoanTerms``:
  * floating rate   - ``rate_resets`` (keep_emi or keep_tenure each); a reset
                      applies from the installment covering its month,
  * interest-only   - the first ``interest_only_months`` pay interest only; the
                      EMI is then set to repay the balance over the rest of the tenure,
  * step-up         - the installment grows ``step_up_percent`` every 12 months.
Scenario levers are applied on top (a scenario rate change wins over a
contractual reset in the same month).

Per installment:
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

from app.engine.emi import (
    MAX_TENURE_MONTHS,
    calculate_emi,
    calculate_step_up_emi,
    installments_for,
    periodic_rate,
    step_ups_before,
    validate_core_inputs,
)
from app.engine.errors import EngineValidationError
from app.engine.money import (
    ENGINE_CONTEXT,
    HUNDRED,
    ONE,
    SETTLEMENT_TOLERANCE,
    ZERO,
    D,
    to_money,
)
from app.engine.prepayment import PrepaymentPlan
from app.utils.dates import add_months

RateChangeMode = Literal["keep_emi", "keep_tenure"]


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


MAX_STEP_UP_PERCENT = Decimal(50)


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
    emi: Decimal | None = None  # contractual installment; computed when absent
    period_months: int = 1
    rate_resets: tuple[RateChange, ...] = ()
    interest_only_months: int = 0
    step_up_percent: Decimal = ZERO
    step_up_offset_months: int = 0  # months already elapsed in the current step-up year

    def __post_init__(self) -> None:
        object.__setattr__(self, "principal", D(self.principal))
        object.__setattr__(self, "annual_rate", D(self.annual_rate))
        object.__setattr__(self, "step_up_percent", D(self.step_up_percent))
        object.__setattr__(self, "rate_resets", tuple(self.rate_resets))
        if self.emi is not None:
            object.__setattr__(self, "emi", D(self.emi))
        validate_core_inputs(self.principal, self.annual_rate, self.months)
        installments_for(self.months, self.period_months)
        if self.emi is not None and self.emi <= ZERO:
            raise EngineValidationError("INVALID_LOAN_PARAMETER", "EMI must be greater than zero", "emi")
        io = self.interest_only_months
        if io < 0 or io >= self.months:
            raise EngineValidationError(
                "INVALID_LOAN_PARAMETER",
                "Interest-only months must be at least 0 and shorter than the tenure",
                "interest_only_months",
            )
        installments_for(io, self.period_months, "interest_only_months")
        if self.step_up_percent < ZERO or self.step_up_percent > MAX_STEP_UP_PERCENT:
            raise EngineValidationError(
                "INVALID_LOAN_PARAMETER",
                f"Step-up must be between 0% and {MAX_STEP_UP_PERCENT}% a year",
                "step_up_percent",
            )
        if io and self.step_up_percent:
            raise EngineValidationError(
                "INVALID_LOAN_PARAMETER", "A loan is either interest-only or step-up, not both", "repayment_type"
            )
        if not 0 <= self.step_up_offset_months < 12:
            raise EngineValidationError(
                "INVALID_LOAN_PARAMETER", "step_up_offset_months must be between 0 and 11", "step_up_offset_months"
            )
        _index_unique(self.rate_resets, "INVALID_RATE_CHANGE")

    @property
    def is_amortizing(self) -> bool:
        """Plain level-installment loan (no interest-only phase, no step-up)."""
        return not self.interest_only_months and not self.step_up_percent

    def installment_for(self, balance: Decimal, annual_rate: Decimal, months: int, offset: int = 0) -> Decimal:
        """Installment that repays ``balance`` over ``months`` under this loan's repayment structure."""
        if self.step_up_percent:
            return calculate_step_up_emi(
                balance, annual_rate, months, self.step_up_percent, self.period_months, offset % 12
            )
        return calculate_emi(balance, annual_rate, months, self.period_months)

    def resolved_emi(self) -> Decimal:
        """The contractual amortizing installment (after any interest-only phase)."""
        if self.emi is not None:
            return self.emi
        return self.installment_for(
            self.principal, self.annual_rate, self.months - self.interest_only_months, self.step_up_offset_months
        )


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
    period_months: int = 1
    extra: dict[str, Decimal] = field(default_factory=dict)

    @property
    def months(self) -> int:
        """Months until the loan is repaid (installments x months per installment)."""
        return len(self.installments) * self.period_months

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


def _month_date(first: date | None, month: int, period_months: int) -> date | None:
    """Calendar date of loan month ``month``.

    An installment is paid in arrears at the end of the months it covers, so
    the last month of installment k falls on its payment date.
    """
    return add_months(first, month - period_months) if first else None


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
    # Contractual resets first, scenario changes override the same month.
    rate_by_month: dict[int, RateChange] = {
        **_index_unique(terms.rate_resets, "INVALID_RATE_CHANGE"),
        **_index_unique(rate_changes, "INVALID_RATE_CHANGE"),
    }
    emi_by_month: dict[int, EmiChange] = _index_unique(emi_changes, "INVALID_EMI_CHANGE")

    pm = terms.period_months
    io_installments = terms.interest_only_months // pm
    step = ONE + terms.step_up_percent / HUNDRED
    first = terms.first_payment_date

    balance = terms.principal
    annual_rate = terms.annual_rate
    r = periodic_rate(annual_rate, pm)
    emi = D(emi_override) if emi_override is not None else terms.resolved_emi()
    if emi <= ZERO:
        raise EngineValidationError("INVALID_LOAN_PARAMETER", "EMI must be greater than zero", "emi")
    recompute_after_io = terms.emi is None and emi_override is None
    initial_emi = emi
    max_emi = ZERO

    cumulative_interest = ZERO
    cumulative_principal = ZERO
    total_prepayment = ZERO
    total_payment = ZERO
    installments: list[Installment] = []
    k = 0

    while balance > ZERO:
        k += 1
        lo, hi = (k - 1) * pm + 1, k * pm  # months covered by this installment
        if hi > max_periods:
            raise EngineValidationError(
                "SCHEDULE_DOES_NOT_CONVERGE",
                f"Loan is not repaid within {max_periods} months under these terms",
            )
        interest_only = k <= io_installments

        if k == io_installments + 1 and io_installments and recompute_after_io:
            # End of the interest-only phase: repay what is left over the rest of the tenure.
            emi = terms.installment_for(balance, annual_rate, max(terms.months - (lo - 1), pm))
        if (
            k > 1
            and terms.step_up_percent
            and step_ups_before(k, pm, terms.step_up_offset_months)
            > step_ups_before(k - 1, pm, terms.step_up_offset_months)
        ):
            emi = emi * step

        for month in range(lo, hi + 1):
            change = rate_by_month.get(month)
            if change is not None:
                annual_rate = change.annual_rate
                r = periodic_rate(annual_rate, pm)
                if change.mode == "keep_tenure" and not interest_only:
                    remaining = max(terms.months - (lo - 1), pm)
                    remaining -= remaining % pm
                    emi = terms.installment_for(
                        balance, annual_rate, max(remaining, pm), terms.step_up_offset_months + lo - 1
                    )
            step_change = emi_by_month.get(month)
            if step_change is not None:
                emi = emi * step_change.factor

        payment_date = add_months(first, lo - 1) if first else None
        opening = balance
        interest = opening * r
        payoff = opening + interest

        if interest_only:
            due = interest
            principal_part = ZERO
        else:
            due = emi
            max_emi = max(max_emi, emi)
            if payoff <= emi + SETTLEMENT_TOLERANCE:
                principal_part = opening
            else:
                if emi <= interest:
                    if terms.step_up_percent:
                        raise EngineValidationError(
                            "NEGATIVE_AMORTIZATION",
                            "Step-up is too steep: the early EMIs would not cover the interest. "
                            "Lower the step-up percentage or the tenure",
                            "step_up_percent",
                        )
                    raise EngineValidationError(
                        "NEGATIVE_AMORTIZATION",
                        "EMI does not cover the interest due; the balance would never decrease",
                        "emi",
                    )
                principal_part = emi - interest

        after_installment = opening - principal_part
        planned = ZERO
        if prepayments is not None:
            for month in range(lo, hi + 1):
                planned += prepayments.amount_for(month, _month_date(first, month, pm))
        if planned < ZERO:
            raise EngineValidationError("INVALID_PREPAYMENT", "Prepayment must not be negative", "amount")
        prepay = min(planned, after_installment)
        closing = after_installment - prepay
        if closing <= SETTLEMENT_TOLERANCE:
            # Sub-paisa residue from full-precision arithmetic is settled in this installment.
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
                period=k,
                payment_date=payment_date,
                opening_balance=opening,
                emi=due,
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
        max_emi=max_emi if max_emi > ZERO else initial_emi,  # paid off during an interest-only phase
        period_months=pm,
    )


def growth_factor(annual_rate: Decimal, months: int) -> Decimal:
    """(1 + r)^n for monthly installments - exposed for documentation/tests."""
    with localcontext(ENGINE_CONTEXT):
        return (ONE + periodic_rate(annual_rate)) ** months
