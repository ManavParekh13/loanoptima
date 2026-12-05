from datetime import date
from decimal import Decimal

import pytest

from app.engine.amortization import LoanTerms
from app.engine.errors import EngineValidationError
from app.engine.money import ZERO
from app.engine.optimizer import OptimizationConstraints, optimize
from app.engine.refinance import RefinanceOffer, analyze_refinance
from app.engine.scenario import ScenarioType, run_scenario

HOME = LoanTerms(Decimal(5_000_000), Decimal("8.5"), 240, date(2027, 1, 5))


@pytest.mark.parametrize(
    ("kind", "params"),
    [
        ("monthly_prepayment", {"amount": 10_000}),
        ("annual_prepayment", {"amount": 50_000, "month": 3}),
        ("one_time_prepayment", {"amount": 200_000, "period": 18}),
        ("emi_increase", {"percent": 10}),
        ("tenure_reduction", {"target_months": 180}),
        ("rate_change", {"new_rate": "7.5"}),
    ],
)
def test_every_saving_scenario_saves_interest_and_time(kind, params):
    r = run_scenario(HOME, kind, params)
    assert r.comparison.interest_saved > 0
    assert r.comparison.tenure_reduction > 0


def test_baseline_scenario_compares_to_itself():
    r = run_scenario(HOME, "baseline")
    assert r.comparison.interest_saved == ZERO
    assert r.comparison.tenure_reduction == 0


def test_scenarios_do_not_mutate_baseline_terms():
    before = HOME
    run_scenario(HOME, "monthly_prepayment", {"amount": 10_000})
    run_scenario(HOME, "refinancing", {"new_rate": 7})
    assert HOME == before and HOME.principal == Decimal(5_000_000)


def test_prepayment_penalty_reduces_net_savings():
    free = run_scenario(HOME, "monthly_prepayment", {"amount": 10_000})
    paid = run_scenario(HOME, "monthly_prepayment", {"amount": 10_000, "prepayment_penalty_percent": 2})
    assert paid.metrics.prepayment_penalties > 0
    assert paid.comparison.net_savings < free.comparison.net_savings
    assert paid.comparison.interest_saved == free.comparison.interest_saved


def test_prepayment_exceeding_outstanding_rejected():
    with pytest.raises(EngineValidationError) as exc:
        run_scenario(HOME, "one_time_prepayment", {"amount": 6_000_000, "period": 1})
    assert exc.value.code == "PREPAYMENT_EXCEEDS_OUTSTANDING"


@pytest.mark.parametrize(
    ("kind", "params"),
    [
        ("monthly_prepayment", {}),
        ("monthly_prepayment", {"amount": -5}),
        ("one_time_prepayment", {"amount": 1000, "period": 999}),
        ("emi_increase", {"percent": 0}),
        ("tenure_reduction", {"target_months": 240}),
        ("rate_change", {"new_rate": -1}),
        ("rate_change", {"new_rate": 7, "mode": "sideways"}),
        ("annual_prepayment", {"amount": 1000, "month": 13}),
        ("nonsense", {}),
    ],
)
def test_invalid_scenario_parameters(kind, params):
    with pytest.raises(EngineValidationError):
        run_scenario(HOME, kind, params)


def test_refinancing_fees_reduce_net_savings_and_breakeven_exists():
    offer = RefinanceOffer(Decimal("7.6"), processing_fee_percent=Decimal("0.5"), fixed_fees=Decimal(15_000))
    a = analyze_refinance(HOME, offer)
    assert a.gross_interest_saving > a.net_savings > 0
    assert a.upfront_costs == Decimal(25_000) + Decimal(15_000)
    assert a.breakeven_month is not None and a.breakeven_month < 60


def test_refinancing_not_worthwhile_when_fees_exceed_savings():
    short = LoanTerms(Decimal(100_000), Decimal(9), 6)
    a = analyze_refinance(short, RefinanceOffer(Decimal("8.9"), fixed_fees=Decimal(5_000)))
    assert a.net_savings < 0
    assert a.breakeven_month is None


def test_financed_fees_increase_new_principal():
    offer = RefinanceOffer(Decimal("7.6"), fixed_fees=Decimal(10_000), finance_fees=True)
    a = analyze_refinance(HOME, offer)
    assert a.new_terms.principal == Decimal(5_010_000)
    assert a.upfront_costs == ZERO


def test_optimizer_ranks_deterministically_and_respects_budget():
    c = OptimizationConstraints(monthly_budget=Decimal(10_000), lump_sum_available=Decimal(200_000),
                                market_rate=Decimal("7.6"))
    a, b = optimize(HOME, c), optimize(HOME, c)
    assert [e.candidate.name for e in a.ranked] == [e.candidate.name for e in b.ranked]
    for e in a.ranked:
        assert e.comparison.extra_monthly_cash <= Decimal("10000.01")
    assert a.recommended.candidate.scenario_type is not ScenarioType.BASELINE
    # EMI +20% (8,678/month) fits; nothing infeasible should be ranked.
    assert all(e.feasible for e in a.ranked)


def test_optimizer_marks_over_budget_strategies_infeasible():
    c = OptimizationConstraints(monthly_budget=Decimal(3_000))
    r = optimize(HOME, c)
    names = {e.candidate.name for e in r.infeasible}
    assert "EMI +10%" in names and "EMI +20%" in names


def test_optimizer_with_no_budget_recommends_baseline():
    r = optimize(HOME, OptimizationConstraints())
    assert r.recommended.candidate.scenario_type is ScenarioType.BASELINE


def test_high_liquidity_preference_does_not_pick_lowest_interest_blindly():
    c = dict(monthly_budget=Decimal(20_000), lump_sum_available=Decimal(500_000))
    low = optimize(HOME, OptimizationConstraints(**c, liquidity_preference="low"))
    high = optimize(HOME, OptimizationConstraints(**c, liquidity_preference="high"))
    max_saver = max(low.ranked, key=lambda e: e.comparison.net_savings)
    assert low.recommended.candidate.name == max_saver.candidate.name
    assert high.recommended.candidate.name != max_saver.candidate.name
