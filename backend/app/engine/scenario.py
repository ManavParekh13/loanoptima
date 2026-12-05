"""Scenario engine.

Every scenario branches independently from an immutable ``LoanTerms``
baseline: scenarios never mutate the loan, and each one is a pure function
of (baseline terms, scenario type, parameters).

    Original loan (immutable)
        +-- A baseline
        +-- B monthly_prepayment      +-- E emi_increase
        +-- C annual_prepayment       +-- F tenure_reduction
        +-- D one_time_prepayment     +-- G rate_change
                                      +-- H refinancing
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, localcontext
from enum import StrEnum
from typing import Any

from app.engine.amortization import EmiChange, LoanTerms, RateChange, Schedule, generate_schedule
from app.engine.errors import EngineValidationError
from app.engine.money import ENGINE_CONTEXT, HUNDRED, ZERO, D, to_money
from app.engine.prepayment import (
    AnnualPrepayment,
    CompositePrepayment,
    MonthlyPrepayment,
    OneTimePrepayment,
    PrepaymentPlan,
)
from app.engine.refinance import RefinanceOffer, refinance_terms
from app.engine.restructuring import emi_for_target_tenure, emi_increase, rate_reset


class ScenarioType(StrEnum):
    BASELINE = "baseline"
    MONTHLY_PREPAYMENT = "monthly_prepayment"
    ANNUAL_PREPAYMENT = "annual_prepayment"
    ONE_TIME_PREPAYMENT = "one_time_prepayment"
    EMI_INCREASE = "emi_increase"
    TENURE_REDUCTION = "tenure_reduction"
    RATE_CHANGE = "rate_change"
    REFINANCING = "refinancing"


@dataclass(frozen=True)
class Levers:
    """Everything a scenario can change relative to the baseline."""

    prepayments: tuple[PrepaymentPlan, ...] = ()
    emi_override: Decimal | None = None
    emi_changes: tuple[EmiChange, ...] = ()
    rate_changes: tuple[RateChange, ...] = ()
    refinance: RefinanceOffer | None = None
    prepayment_penalty_percent: Decimal = ZERO


@dataclass(frozen=True)
class ScenarioMetrics:
    emi: Decimal
    max_emi: Decimal
    total_interest: Decimal
    total_principal: Decimal
    total_prepayment: Decimal
    total_payment: Decimal
    upfront_costs: Decimal
    prepayment_penalties: Decimal
    total_cash_outflow: Decimal
    months_to_completion: int
    monthly_cash_requirement: Decimal
    largest_lump_sum: Decimal
    completion_date: date | None

    def rounded(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in self.__dict__.items():
            out[key] = to_money(value) if isinstance(value, Decimal) else value
        return out


@dataclass(frozen=True)
class ScenarioComparison:
    interest_saved: Decimal
    principal_saved: Decimal
    tenure_reduction: int
    cash_outflow_saved: Decimal
    extra_monthly_cash: Decimal

    @property
    def net_savings(self) -> Decimal:
        return self.cash_outflow_saved

    def rounded(self) -> dict[str, Any]:
        return {
            "interest_saved": to_money(self.interest_saved),
            "principal_saved": to_money(self.principal_saved),
            "tenure_reduction": self.tenure_reduction,
            "cash_outflow_saved": to_money(self.cash_outflow_saved),
            "net_savings": to_money(self.net_savings),
            "extra_monthly_cash": to_money(self.extra_monthly_cash),
        }


@dataclass(frozen=True)
class ScenarioResult:
    name: str
    scenario_type: ScenarioType
    parameters: Mapping[str, Any]
    schedule: Schedule
    metrics: ScenarioMetrics
    comparison: ScenarioComparison | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)


# --------------------------------------------------------------------------- params


def _get(params: Mapping[str, Any], key: str, default: Any = ...) -> Any:
    if key in params and params[key] is not None:
        return params[key]
    if default is ...:
        raise EngineValidationError("INVALID_SCENARIO_PARAMETER", f"Missing scenario parameter: {key}", key)
    return default


def _int(params: Mapping[str, Any], key: str, default: Any = ...) -> Any:
    value = _get(params, key, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | str | Decimal | float):
        raise EngineValidationError("INVALID_SCENARIO_PARAMETER", f"{key} must be an integer", key)
    dec = D(value)
    if dec != dec.to_integral_value():
        raise EngineValidationError("INVALID_SCENARIO_PARAMETER", f"{key} must be an integer", key)
    return int(dec)


def _dec(params: Mapping[str, Any], key: str, default: Any = ...) -> Decimal:
    value = _get(params, key, default)
    try:
        return D(value)
    except (TypeError, ValueError) as exc:
        raise EngineValidationError("INVALID_SCENARIO_PARAMETER", f"{key} must be a number", key) from exc


def _check_amount_vs_outstanding(amount: Decimal, terms: LoanTerms, key: str = "amount") -> None:
    if amount > terms.principal:
        raise EngineValidationError(
            "PREPAYMENT_EXCEEDS_OUTSTANDING",
            "Prepayment amount must not exceed the outstanding principal",
            key,
        )


def _check_period_in_range(period: int, terms: LoanTerms, key: str) -> None:
    if period < 1 or period > terms.months:
        raise EngineValidationError("INVALID_SCENARIO_PARAMETER", f"{key} must be between 1 and {terms.months}", key)


def build_levers(terms: LoanTerms, scenario_type: ScenarioType | str, params: Mapping[str, Any]) -> Levers:
    """Validate scenario parameters and translate them into engine levers."""
    try:
        kind = ScenarioType(scenario_type)
    except ValueError as exc:
        raise EngineValidationError(
            "INVALID_SCENARIO_TYPE", f"Unknown scenario type: {scenario_type}", "scenario_type"
        ) from exc

    penalty = _dec(params, "prepayment_penalty_percent", ZERO)
    if penalty < ZERO or penalty > HUNDRED:
        raise EngineValidationError(
            "INVALID_SCENARIO_PARAMETER",
            "prepayment_penalty_percent must be between 0 and 100",
            "prepayment_penalty_percent",
        )

    if kind is ScenarioType.BASELINE:
        return Levers()

    if kind is ScenarioType.MONTHLY_PREPAYMENT:
        amount = _dec(params, "amount")
        _check_amount_vs_outstanding(amount, terms)
        start = _int(params, "start_period", 1)
        _check_period_in_range(start, terms, "start_period")
        plans: list[PrepaymentPlan] = [MonthlyPrepayment(amount, start, _int(params, "end_period", None))]
        if _get(params, "one_time_amount", None) is not None:
            # Optional lump sum on top of the monthly plan (used by the optimizer's combined strategy).
            lump = _dec(params, "one_time_amount")
            _check_amount_vs_outstanding(lump, terms, "one_time_amount")
            lump_period = _int(params, "one_time_period", 1)
            _check_period_in_range(lump_period, terms, "one_time_period")
            plans.append(OneTimePrepayment(lump, lump_period))
        return Levers(prepayments=tuple(plans), prepayment_penalty_percent=penalty)

    if kind is ScenarioType.ANNUAL_PREPAYMENT:
        amount = _dec(params, "amount")
        _check_amount_vs_outstanding(amount, terms)
        start = _int(params, "start_period", 12)
        _check_period_in_range(start, terms, "start_period")
        plan = AnnualPrepayment(amount, _int(params, "month", None), start)
        return Levers(prepayments=(plan,), prepayment_penalty_percent=penalty)

    if kind is ScenarioType.ONE_TIME_PREPAYMENT:
        amount = _dec(params, "amount")
        _check_amount_vs_outstanding(amount, terms)
        period = _int(params, "period", 1)
        _check_period_in_range(period, terms, "period")
        return Levers(prepayments=(OneTimePrepayment(amount, period),), prepayment_penalty_percent=penalty)

    if kind is ScenarioType.EMI_INCREASE:
        period = _int(params, "effective_period", 1)
        _check_period_in_range(period, terms, "effective_period")
        return Levers(emi_changes=(emi_increase(_dec(params, "percent"), period),))

    if kind is ScenarioType.TENURE_REDUCTION:
        target = _int(params, "target_months")
        return Levers(emi_override=emi_for_target_tenure(terms, target))

    if kind is ScenarioType.RATE_CHANGE:
        period = _int(params, "effective_period", 1)
        _check_period_in_range(period, terms, "effective_period")
        mode = _get(params, "mode", "keep_emi")
        return Levers(rate_changes=(rate_reset(_dec(params, "new_rate"), period, mode),))

    # REFINANCING
    offer = RefinanceOffer(
        new_rate=_dec(params, "new_rate"),
        new_tenure_months=_int(params, "new_tenure_months", None),
        processing_fee_percent=_dec(params, "processing_fee_percent", ZERO),
        fixed_fees=_dec(params, "fixed_fees", ZERO),
        foreclosure_penalty_percent=_dec(params, "foreclosure_penalty_percent", ZERO),
        finance_fees=bool(_get(params, "finance_fees", False)),
    )
    return Levers(refinance=offer)


# --------------------------------------------------------------------------- run


def simulate(terms: LoanTerms, levers: Levers) -> tuple[Schedule, ScenarioMetrics]:
    with localcontext(ENGINE_CONTEXT):
        upfront = ZERO
        run_terms = terms
        if levers.refinance is not None:
            run_terms, _, _, _, upfront = refinance_terms(terms, levers.refinance)

        plan = CompositePrepayment.of(levers.prepayments) if levers.prepayments else None
        schedule = generate_schedule(
            run_terms,
            prepayments=plan,
            emi_override=levers.emi_override,
            rate_changes=levers.rate_changes,
            emi_changes=levers.emi_changes,
        )
        penalties = schedule.total_prepayment * levers.prepayment_penalty_percent / HUNDRED
        recurring = plan.recurring_monthly_amount if plan else ZERO
        lump = plan.largest_lump_sum if plan else ZERO
        last = schedule.installments[-1]
        metrics = ScenarioMetrics(
            emi=schedule.initial_emi,
            max_emi=schedule.max_emi,
            total_interest=schedule.total_interest,
            total_principal=schedule.total_principal,
            total_prepayment=schedule.total_prepayment,
            total_payment=schedule.total_payment,
            upfront_costs=upfront,
            prepayment_penalties=penalties,
            total_cash_outflow=schedule.total_payment + upfront + penalties,
            months_to_completion=schedule.months,
            # Per-month view: a quarterly installment counts as a third of it each month.
            monthly_cash_requirement=schedule.max_emi / schedule.period_months + recurring,
            largest_lump_sum=lump,
            completion_date=last.payment_date,
        )
        return schedule, metrics


def compare(metrics: ScenarioMetrics, baseline: ScenarioMetrics) -> ScenarioComparison:
    with localcontext(ENGINE_CONTEXT):
        return ScenarioComparison(
            interest_saved=baseline.total_interest - metrics.total_interest,
            principal_saved=baseline.total_principal - metrics.total_principal,
            tenure_reduction=baseline.months_to_completion - metrics.months_to_completion,
            cash_outflow_saved=baseline.total_cash_outflow - metrics.total_cash_outflow,
            extra_monthly_cash=metrics.monthly_cash_requirement - baseline.monthly_cash_requirement,
        )


def run_scenario(
    terms: LoanTerms,
    scenario_type: ScenarioType | str,
    params: Mapping[str, Any] | None = None,
    *,
    name: str | None = None,
    baseline: ScenarioMetrics | None = None,
) -> ScenarioResult:
    params = dict(params or {})
    levers = build_levers(terms, scenario_type, params)
    kind = ScenarioType(scenario_type)
    schedule, metrics = simulate(terms, levers)
    if baseline is None:
        baseline = metrics if kind is ScenarioType.BASELINE else simulate(terms, Levers())[1]
    return ScenarioResult(
        name=name or kind.value.replace("_", " ").title(),
        scenario_type=kind,
        parameters=params,
        schedule=schedule,
        metrics=metrics,
        comparison=compare(metrics, baseline),
    )
