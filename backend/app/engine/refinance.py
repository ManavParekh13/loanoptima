"""Deterministic refinancing comparison (Scenario H).

Compares continuing the current loan with closing it and taking a new loan
for the outstanding balance at a new rate, including:

  * processing fee  - percent of the new loan amount,
  * fixed fees      - legal / valuation / stamp duty etc.,
  * foreclosure penalty on the existing loan - percent of outstanding,
  * fees may be paid upfront or financed into the new principal.

net_savings = (current total cash outflow) - (new loan cash outflow + upfront costs)
This number - not the ML score - is the authoritative answer.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext

from app.engine.amortization import LoanTerms, Schedule, generate_schedule
from app.engine.errors import EngineValidationError
from app.engine.money import ENGINE_CONTEXT, HUNDRED, ZERO, D


@dataclass(frozen=True)
class RefinanceOffer:
    new_rate: Decimal
    new_tenure_months: int | None = None
    processing_fee_percent: Decimal = ZERO
    fixed_fees: Decimal = ZERO
    foreclosure_penalty_percent: Decimal = ZERO
    finance_fees: bool = False

    def __post_init__(self) -> None:
        for name in ("new_rate", "processing_fee_percent", "fixed_fees", "foreclosure_penalty_percent"):
            object.__setattr__(self, name, D(getattr(self, name)))
        if self.new_rate < ZERO:
            raise EngineValidationError(
                "INVALID_SCENARIO_PARAMETER", "New interest rate must be greater than or equal to zero", "new_rate"
            )
        for name in ("processing_fee_percent", "foreclosure_penalty_percent"):
            value = getattr(self, name)
            if value < ZERO or value > HUNDRED:
                raise EngineValidationError("INVALID_SCENARIO_PARAMETER", f"{name} must be between 0 and 100", name)
        if self.fixed_fees < ZERO:
            raise EngineValidationError("INVALID_SCENARIO_PARAMETER", "fixed_fees must not be negative", "fixed_fees")
        if self.new_tenure_months is not None and self.new_tenure_months < 1:
            raise EngineValidationError(
                "INVALID_SCENARIO_PARAMETER", "new_tenure_months must be at least 1", "new_tenure_months"
            )


@dataclass(frozen=True)
class RefinanceAnalysis:
    current: Schedule
    refinanced: Schedule
    new_terms: LoanTerms
    processing_fee: Decimal
    fixed_fees: Decimal
    foreclosure_penalty: Decimal
    financed_costs: Decimal
    upfront_costs: Decimal
    total_costs: Decimal
    gross_interest_saving: Decimal
    net_savings: Decimal
    breakeven_month: int | None

    @property
    def current_cash_outflow(self) -> Decimal:
        return self.current.total_payment

    @property
    def refinanced_cash_outflow(self) -> Decimal:
        return self.refinanced.total_payment + self.upfront_costs


def refinance_terms(terms: LoanTerms, offer: RefinanceOffer) -> tuple[LoanTerms, Decimal, Decimal, Decimal, Decimal]:
    """Return (new_terms, processing_fee, foreclosure_penalty, financed, upfront)."""
    with localcontext(ENGINE_CONTEXT):
        foreclosure = terms.principal * offer.foreclosure_penalty_percent / HUNDRED
        base_amount = terms.principal
        processing = base_amount * offer.processing_fee_percent / HUNDRED
        fees = processing + offer.fixed_fees + foreclosure
        financed = fees if offer.finance_fees else ZERO
        upfront = ZERO if offer.finance_fees else fees
        # The new loan is a plain fixed-rate amortizing loan with the same installment frequency.
        new_terms = LoanTerms(
            principal=base_amount + financed,
            annual_rate=offer.new_rate,
            months=offer.new_tenure_months or terms.months,
            first_payment_date=terms.first_payment_date,
            period_months=terms.period_months,
        )
        return new_terms, processing, foreclosure, financed, upfront


def analyze_refinance(terms: LoanTerms, offer: RefinanceOffer, current: Schedule | None = None) -> RefinanceAnalysis:
    with localcontext(ENGINE_CONTEXT):
        current = current or generate_schedule(terms)
        new_terms, processing, foreclosure, financed, upfront = refinance_terms(terms, offer)
        refinanced = generate_schedule(new_terms)

        total_costs = processing + offer.fixed_fees + foreclosure
        gross = current.total_interest - refinanced.total_interest
        net = current.total_payment - (refinanced.total_payment + upfront)

        # Breakeven: first month where cumulative payment savings cover upfront costs.
        # Both schedules share the installment frequency, so they line up installment by installment.
        breakeven: int | None = None
        if net > ZERO:
            cumulative = -upfront
            n_cur, n_new = len(current.installments), len(refinanced.installments)
            for i in range(max(n_cur, n_new)):
                cur = current.installments[i].total_payment if i < n_cur else ZERO
                new = refinanced.installments[i].total_payment if i < n_new else ZERO
                cumulative += cur - new
                if cumulative >= ZERO:
                    breakeven = (i + 1) * terms.period_months
                    break

        return RefinanceAnalysis(
            current=current,
            refinanced=refinanced,
            new_terms=new_terms,
            processing_fee=processing,
            fixed_fees=offer.fixed_fees,
            foreclosure_penalty=foreclosure,
            financed_costs=financed,
            upfront_costs=upfront,
            total_costs=total_costs,
            gross_interest_saving=gross,
            net_savings=net,
            breakeven_month=breakeven,
        )
