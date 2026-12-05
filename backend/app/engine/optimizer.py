"""Optimization engine.

Generates candidate strategies from the borrower's constraints, filters out
infeasible ones, and ranks the rest. It deliberately does NOT just pick the
lowest-interest option:

    score = w_savings   * net_savings / best_net_savings
          + w_tenure    * tenure_reduction / best_tenure_reduction
          + w_liquidity * (1 - cash_utilisation)

* net_savings already subtracts prepayment penalties and refinancing costs.
* cash_utilisation is how much of the stated monthly budget / lump sum a
  strategy consumes (0 = none, 1 = all of it).
* weights depend on the borrower's liquidity preference.

Everything is Decimal and ties are broken by name, so the ranking is
deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, localcontext
from typing import Any, Literal

from app.engine.amortization import LoanTerms
from app.engine.emi import calculate_emi
from app.engine.errors import EngineValidationError
from app.engine.money import ENGINE_CONTEXT, ONE, ZERO, D
from app.engine.scenario import (
    Levers,
    ScenarioComparison,
    ScenarioMetrics,
    ScenarioType,
    build_levers,
    compare,
    simulate,
)

LiquidityPreference = Literal["low", "balanced", "high"]

WEIGHTS: dict[str, tuple[Decimal, Decimal, Decimal]] = {
    # (savings, tenure, liquidity)
    "low": (Decimal("0.70"), Decimal("0.20"), Decimal("0.10")),
    "balanced": (Decimal("0.50"), Decimal("0.20"), Decimal("0.30")),
    "high": (Decimal("0.35"), Decimal("0.15"), Decimal("0.50")),
}

EMI_STEP_UPS = (Decimal(5), Decimal(10), Decimal(20))
BUDGET_FRACTIONS = (Decimal("0.5"), Decimal(1))
BUDGET_TOLERANCE = Decimal("0.01")


@dataclass(frozen=True)
class OptimizationConstraints:
    monthly_budget: Decimal = ZERO  # extra cash per month available above current EMI
    lump_sum_available: Decimal = ZERO  # cash available now for a one-time prepayment
    annual_lump_sum: Decimal = ZERO  # cash available once a year (bonus etc.)
    prepayment_penalty_percent: Decimal = ZERO
    market_rate: Decimal | None = None
    refinance_processing_fee_percent: Decimal = Decimal("0.5")
    refinance_fixed_fees: Decimal = ZERO
    foreclosure_penalty_percent: Decimal = ZERO
    liquidity_preference: LiquidityPreference = "balanced"

    def __post_init__(self) -> None:
        for name in (
            "monthly_budget",
            "lump_sum_available",
            "annual_lump_sum",
            "prepayment_penalty_percent",
            "refinance_processing_fee_percent",
            "refinance_fixed_fees",
            "foreclosure_penalty_percent",
        ):
            value = D(getattr(self, name))
            if value < ZERO:
                raise EngineValidationError("INVALID_CONSTRAINT", f"{name} must not be negative", name)
            object.__setattr__(self, name, value)
        if self.market_rate is not None:
            rate = D(self.market_rate)
            if rate < ZERO:
                raise EngineValidationError("INVALID_CONSTRAINT", "market_rate must not be negative", "market_rate")
            object.__setattr__(self, "market_rate", rate)
        if self.liquidity_preference not in WEIGHTS:
            raise EngineValidationError(
                "INVALID_CONSTRAINT", "liquidity_preference must be low, balanced or high", "liquidity_preference"
            )


@dataclass(frozen=True)
class Candidate:
    name: str
    scenario_type: ScenarioType
    parameters: dict[str, Any]


@dataclass
class RankedCandidate:
    candidate: Candidate
    metrics: ScenarioMetrics | None
    comparison: ScenarioComparison | None
    feasible: bool
    reasons: list[str] = field(default_factory=list)
    score: Decimal = ZERO
    rank: int | None = None


@dataclass(frozen=True)
class OptimizationResult:
    baseline: ScenarioMetrics
    ranked: list[RankedCandidate]
    infeasible: list[RankedCandidate]
    recommended: RankedCandidate
    weights: tuple[Decimal, Decimal, Decimal]


def _whole(amount: Decimal) -> Decimal:
    return amount.quantize(ONE, rounding=ROUND_DOWN)


def _min_feasible_tenure(terms: LoanTerms, emi_ceiling: Decimal) -> int | None:
    """Smallest tenure (months) whose installment fits under ``emi_ceiling``.

    Searched in whole installments, since the installment falls as tenure grows.
    Only level-EMI loans: interest-only and step-up loans have no single EMI to cap.
    """
    if not terms.is_amortizing:
        return None
    pm = terms.period_months

    def emi_for(n: int) -> Decimal:
        return calculate_emi(terms.principal, terms.annual_rate, n * pm, pm)

    lo, hi = 1, terms.months // pm - 1
    if hi < 1 or emi_for(hi) > emi_ceiling:
        return None
    while lo < hi:
        mid = (lo + hi) // 2
        if emi_for(mid) <= emi_ceiling:
            hi = mid
        else:
            lo = mid + 1
    return lo * pm


def generate_candidates(terms: LoanTerms, c: OptimizationConstraints) -> list[Candidate]:
    penalty = {"prepayment_penalty_percent": str(c.prepayment_penalty_percent)} if c.prepayment_penalty_percent else {}
    out: list[Candidate] = [Candidate("Baseline", ScenarioType.BASELINE, {})]
    emi = terms.resolved_emi()

    if c.monthly_budget > ZERO:
        for fraction in BUDGET_FRACTIONS:
            amount = min(_whole(c.monthly_budget * fraction), _whole(terms.principal))
            if amount > ZERO:
                out.append(
                    Candidate(
                        f"Monthly prepayment {amount}",
                        ScenarioType.MONTHLY_PREPAYMENT,
                        {"amount": str(amount), **penalty},
                    )
                )
        for pct in EMI_STEP_UPS:
            out.append(Candidate(f"EMI +{pct}%", ScenarioType.EMI_INCREASE, {"percent": str(pct)}))
        target = _min_feasible_tenure(terms, emi + c.monthly_budget * terms.period_months)
        if target is not None and target < terms.months:
            out.append(
                Candidate(
                    f"Tenure reduction to {target} months", ScenarioType.TENURE_REDUCTION, {"target_months": target}
                )
            )

    if c.lump_sum_available > ZERO:
        amount = min(_whole(c.lump_sum_available), _whole(terms.principal))
        if amount > ZERO:
            out.append(
                Candidate(
                    f"One-time prepayment {amount}",
                    ScenarioType.ONE_TIME_PREPAYMENT,
                    {"amount": str(amount), "period": 1, **penalty},
                )
            )

    if c.annual_lump_sum > ZERO and terms.months >= 12:
        amount = min(_whole(c.annual_lump_sum), _whole(terms.principal))
        if amount > ZERO:
            out.append(
                Candidate(
                    f"Annual prepayment {amount}",
                    ScenarioType.ANNUAL_PREPAYMENT,
                    {"amount": str(amount), "start_period": 12, **penalty},
                )
            )

    if c.market_rate is not None and c.market_rate < terms.annual_rate:
        out.append(
            Candidate(
                f"Refinance at {c.market_rate}%",
                ScenarioType.REFINANCING,
                {
                    "new_rate": str(c.market_rate),
                    "processing_fee_percent": str(c.refinance_processing_fee_percent),
                    "fixed_fees": str(c.refinance_fixed_fees),
                    "foreclosure_penalty_percent": str(c.foreclosure_penalty_percent),
                },
            )
        )
    return out


def _combined_candidate(terms: LoanTerms, c: OptimizationConstraints) -> Candidate | None:
    """Monthly budget + lump sum together - often the best feasible plan."""
    if c.monthly_budget <= ZERO or c.lump_sum_available <= ZERO:
        return None
    monthly = min(_whole(c.monthly_budget), _whole(terms.principal))
    lump = min(_whole(c.lump_sum_available), _whole(terms.principal))
    if monthly <= ZERO or lump <= ZERO:
        return None
    params: dict[str, Any] = {"amount": str(monthly), "one_time_amount": str(lump), "one_time_period": 1}
    if c.prepayment_penalty_percent:
        params["prepayment_penalty_percent"] = str(c.prepayment_penalty_percent)
    return Candidate(f"Monthly prepayment {monthly} + one-time {lump}", ScenarioType.MONTHLY_PREPAYMENT, params)


def _utilisation(cmp: ScenarioComparison, m: ScenarioMetrics, cand: Candidate, c: OptimizationConstraints) -> Decimal:
    parts = [ZERO]
    if c.monthly_budget > ZERO and cmp.extra_monthly_cash > ZERO:
        parts.append(cmp.extra_monthly_cash / c.monthly_budget)
    if m.largest_lump_sum > ZERO:
        pool = c.annual_lump_sum if cand.scenario_type is ScenarioType.ANNUAL_PREPAYMENT else c.lump_sum_available
        if pool > ZERO:
            parts.append(m.largest_lump_sum / pool)
    if cand.scenario_type is ScenarioType.REFINANCING and c.lump_sum_available > ZERO:
        parts.append(min(m.upfront_costs / c.lump_sum_available, ONE))
    return min(max(parts), ONE)


def _feasibility(cand: Candidate, m: ScenarioMetrics, cmp: ScenarioComparison, c: OptimizationConstraints) -> list[str]:
    reasons: list[str] = []
    if cmp.extra_monthly_cash > c.monthly_budget + BUDGET_TOLERANCE:
        reasons.append(
            f"Needs {cmp.extra_monthly_cash.quantize(ONE, ROUND_HALF_UP)} extra per month; "
            f"budget is {c.monthly_budget.quantize(ONE, ROUND_HALF_UP)}"
        )
    if m.largest_lump_sum > ZERO:
        pool = c.annual_lump_sum if cand.scenario_type is ScenarioType.ANNUAL_PREPAYMENT else c.lump_sum_available
        if m.largest_lump_sum > pool + BUDGET_TOLERANCE:
            reasons.append("Lump sum exceeds the cash available")
    if cand.scenario_type is not ScenarioType.BASELINE and cmp.net_savings <= ZERO:
        reasons.append("No net saving after penalties, fees and costs")
    return reasons


def optimize(terms: LoanTerms, constraints: OptimizationConstraints) -> OptimizationResult:
    with localcontext(ENGINE_CONTEXT):
        _, baseline = simulate(terms, Levers())
        candidates = generate_candidates(terms, constraints)
        combo = _combined_candidate(terms, constraints)
        if combo is not None:
            candidates.append(combo)

        evaluated: list[RankedCandidate] = []
        for cand in candidates:
            try:
                _, metrics = simulate(terms, build_levers(terms, cand.scenario_type, cand.parameters))
            except EngineValidationError as exc:
                evaluated.append(RankedCandidate(cand, None, None, False, [exc.message]))
                continue
            cmp = compare(metrics, baseline)
            reasons = _feasibility(cand, metrics, cmp, constraints)
            evaluated.append(RankedCandidate(cand, metrics, cmp, not reasons, reasons))

        feasible = [e for e in evaluated if e.feasible]
        infeasible = [e for e in evaluated if not e.feasible]

        w_sav, w_ten, w_liq = WEIGHTS[constraints.liquidity_preference]
        best_sav = max((e.comparison.net_savings for e in feasible if e.comparison), default=ZERO)
        best_ten = max((e.comparison.tenure_reduction for e in feasible if e.comparison), default=0)
        for e in feasible:
            if e.comparison is None or e.metrics is None:  # feasible entries always carry both
                raise RuntimeError("feasible candidate without metrics")
            sav = e.comparison.net_savings / best_sav if best_sav > ZERO else ZERO
            ten = D(e.comparison.tenure_reduction) / D(best_ten) if best_ten > 0 else ZERO
            liq = ONE - _utilisation(e.comparison, e.metrics, e.candidate, constraints)
            score = w_sav * max(sav, ZERO) + w_ten * max(ten, ZERO) + w_liq * liq
            e.score = score.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

        feasible.sort(key=lambda e: (-e.score, -(e.comparison.net_savings if e.comparison else ZERO), e.candidate.name))
        for i, e in enumerate(feasible, start=1):
            e.rank = i
        recommended = feasible[0]  # baseline is always feasible
        return OptimizationResult(baseline, feasible, infeasible, recommended, (w_sav, w_ten, w_liq))
