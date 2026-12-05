"""Installment frequency, floating rates, step-up and interest-only loans."""

from datetime import date
from decimal import Decimal, localcontext

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.engine.amortization import LoanTerms, RateChange, generate_schedule
from app.engine.emi import calculate_emi, calculate_step_up_emi
from app.engine.errors import EngineValidationError
from app.engine.money import ENGINE_CONTEXT, to_money
from app.engine.optimizer import OptimizationConstraints, optimize
from app.engine.prepayment import MonthlyPrepayment, OneTimePrepayment
from app.engine.refinance import RefinanceOffer, analyze_refinance
from app.engine.scenario import run_scenario

D = Decimal


def _settles(schedule, principal):
    with localcontext(ENGINE_CONTEXT):
        assert schedule.final_balance == 0
        assert abs(schedule.total_principal - principal) < D("0.000001")
        for prev, cur in zip(schedule.installments, schedule.installments[1:], strict=False):
            assert cur.opening_balance == prev.closing_balance


# --------------------------------------------------------------------------- frequency


def test_quarterly_emi_matches_the_closed_form():
    # r = 12% / 4 = 3% per quarter, 20 installments
    assert to_money(calculate_emi(D(1_000_000), D(12), 60, period_months=3)) == D("67215.71")


def test_quarterly_schedule_has_quarterly_dates_and_months_metric():
    s = generate_schedule(LoanTerms(D(1_000_000), D(12), 60, date(2027, 1, 1), period_months=3))
    assert len(s.installments) == 20
    assert s.months == 60
    assert [i.payment_date for i in s.installments[:3]] == [date(2027, 1, 1), date(2027, 4, 1), date(2027, 7, 1)]
    _settles(s, D(1_000_000))


def test_monthly_prepayment_is_aggregated_per_installment():
    terms = LoanTerms(D(1_000_000), D(12), 60, date(2027, 1, 1), period_months=3)
    s = generate_schedule(terms, prepayments=MonthlyPrepayment(D(5000)))
    assert s.installments[0].prepayment == D(15000)
    _settles(s, D(1_000_000))


def test_prepayment_in_a_month_lands_in_the_covering_installment():
    terms = LoanTerms(D(1_000_000), D(12), 60, period_months=3)
    s = generate_schedule(terms, prepayments=OneTimePrepayment(D(100_000), 5))  # month 5 -> installment 2
    assert [i.period for i in s.installments if i.prepayment] == [2]


def test_tenure_must_be_whole_installments():
    with pytest.raises(EngineValidationError, match="whole number"):
        LoanTerms(D(1_000_000), D(9), 61, period_months=3)
    with pytest.raises(EngineValidationError, match="frequency"):
        LoanTerms(D(1_000_000), D(9), 60, period_months=2)


def test_quarterly_loan_pays_more_interest_than_monthly():
    monthly = generate_schedule(LoanTerms(D(1_000_000), D(12), 60))
    quarterly = generate_schedule(LoanTerms(D(1_000_000), D(12), 60, period_months=3))
    assert quarterly.total_interest > monthly.total_interest


def test_scenarios_and_optimizer_work_in_months_for_quarterly_loans():
    terms = LoanTerms(D(3_000_000), D(9), 180, period_months=3)
    result = run_scenario(terms, "tenure_reduction", {"target_months": 120})
    assert result.metrics.months_to_completion == 120
    with pytest.raises(EngineValidationError, match="whole number"):
        run_scenario(terms, "tenure_reduction", {"target_months": 121})
    opt = optimize(terms, OptimizationConstraints(monthly_budget=D(5000)))
    tenure = [r for r in opt.ranked if r.candidate.scenario_type == "tenure_reduction"]
    assert tenure and tenure[0].candidate.parameters["target_months"] % 3 == 0
    # 5,000 a month of budget is 15,000 per quarterly installment
    assert all(r.comparison.extra_monthly_cash <= D("5000.01") for r in opt.ranked if r.comparison)


def test_refinance_breakeven_is_reported_in_months():
    terms = LoanTerms(D(3_000_000), D(10), 180, period_months=3)
    a = analyze_refinance(terms, RefinanceOffer(new_rate=D(8), fixed_fees=D(20000)))
    assert a.refinanced.period_months == 3
    assert a.breakeven_month is not None and a.breakeven_month % 3 == 0


# --------------------------------------------------------------------------- floating rate


def test_floating_reset_keep_emi_extends_tenure():
    base = generate_schedule(LoanTerms(D(5_000_000), D("8.5"), 240))
    up = generate_schedule(LoanTerms(D(5_000_000), D("8.5"), 240, rate_resets=(RateChange(25, D("9.5")),)))
    assert up.months > base.months
    assert up.installments[24].annual_rate == D("9.5")
    assert up.installments[-1].emi <= up.initial_emi  # last installment may be partial
    _settles(up, D(5_000_000))


def test_floating_reset_keep_tenure_raises_emi_and_ends_on_time():
    s = generate_schedule(
        LoanTerms(D(5_000_000), D("8.5"), 240, rate_resets=(RateChange(25, D("9.5"), "keep_tenure"),))
    )
    assert s.months == 240
    assert s.installments[24].emi > s.installments[23].emi
    _settles(s, D(5_000_000))


def test_scenario_rate_change_overrides_contractual_reset_in_the_same_month():
    terms = LoanTerms(D(5_000_000), D("8.5"), 240, rate_resets=(RateChange(25, D("9.5")),))
    s = generate_schedule(terms, rate_changes=(RateChange(25, D("7.0")),))
    assert s.installments[24].annual_rate == D("7.0")


# --------------------------------------------------------------------------- step-up


def test_step_up_emi_grows_every_twelve_months_and_ends_on_time():
    s = generate_schedule(LoanTerms(D(5_000_000), D(9), 240, step_up_percent=D(2)))
    e = [i.emi for i in s.installments]
    assert e[0] == e[11] < e[12] == e[23] < e[24]
    with localcontext(ENGINE_CONTEXT):
        assert abs(e[12] / e[0] - D("1.02")) < D("1e-20")
    assert s.months == 240
    _settles(s, D(5_000_000))


def test_step_up_starts_lower_than_level_emi():
    level = calculate_emi(D(5_000_000), D(9), 240)
    stepped = calculate_step_up_emi(D(5_000_000), D(9), 240, D(2))
    assert stepped < level


def test_step_up_offset_follows_loan_anniversary():
    s = generate_schedule(LoanTerms(D(5_000_000), D(9), 234, step_up_percent=D(2), step_up_offset_months=6))
    steps = [i.period for prev, i in zip(s.installments, s.installments[1:], strict=False) if i.emi > prev.emi]
    assert steps[:3] == [7, 19, 31]


def test_too_steep_step_up_is_rejected_with_a_clear_message():
    with pytest.raises(EngineValidationError) as exc:
        generate_schedule(LoanTerms(D(5_000_000), D(9), 240, step_up_percent=D(5)))
    assert exc.value.code == "NEGATIVE_AMORTIZATION"
    assert exc.value.field == "step_up_percent"


def test_step_up_with_keep_tenure_reset_still_ends_on_time():
    terms = LoanTerms(
        D(5_000_000), D(9), 240, step_up_percent=D(2), rate_resets=(RateChange(30, D(10), "keep_tenure"),)
    )
    s = generate_schedule(terms)
    assert s.months == 240
    _settles(s, D(5_000_000))


# --------------------------------------------------------------------------- interest-only


def test_interest_only_phase_then_amortizes_over_the_rest():
    s = generate_schedule(LoanTerms(D(5_000_000), D(9), 240, interest_only_months=24))
    assert all(i.principal_component == 0 and to_money(i.emi) == D("37500.00") for i in s.installments[:24])
    assert to_money(s.installments[24].emi) == to_money(calculate_emi(D(5_000_000), D(9), 216))
    assert s.months == 240
    _settles(s, D(5_000_000))


def test_prepayment_during_interest_only_lowers_the_later_emi():
    terms = LoanTerms(D(5_000_000), D(9), 240, interest_only_months=24)
    plain = generate_schedule(terms)
    pre = generate_schedule(terms, prepayments=OneTimePrepayment(D(500_000), 6))
    assert pre.installments[24].emi < plain.installments[24].emi
    assert pre.months == 240


def test_structure_validation():
    with pytest.raises(EngineValidationError, match="either interest-only or step-up"):
        LoanTerms(D(1_000_000), D(9), 120, interest_only_months=12, step_up_percent=D(2))
    with pytest.raises(EngineValidationError, match="shorter than the tenure"):
        LoanTerms(D(1_000_000), D(9), 120, interest_only_months=120)
    with pytest.raises(EngineValidationError, match="Step-up"):
        LoanTerms(D(1_000_000), D(9), 120, step_up_percent=D(60))
    with pytest.raises(EngineValidationError, match="level-EMI"):
        run_scenario(
            LoanTerms(D(1_000_000), D(9), 120, step_up_percent=D(2)), "tenure_reduction", {"target_months": 60}
        )


# --------------------------------------------------------------------------- invariants


@settings(max_examples=60, deadline=None)
@given(
    principal=st.integers(50_000, 20_000_000),
    rate=st.decimals(min_value=0, max_value=18, places=2),
    years=st.integers(1, 30),
    period=st.sampled_from([1, 3, 6, 12]),
    structure=st.sampled_from(["level", "step_up", "interest_only", "floating"]),
)
def test_every_structure_repays_exactly_the_principal(principal, rate, years, period, structure):
    months = years * 12
    kwargs: dict = {"period_months": period}
    if structure == "step_up":
        kwargs["step_up_percent"] = D(1)
    elif structure == "interest_only" and months > 12:
        kwargs["interest_only_months"] = 12
    elif structure == "floating":
        kwargs["rate_resets"] = (RateChange(13, rate + D(1), "keep_tenure"), RateChange(37, rate, "keep_emi"))
    try:
        terms = LoanTerms(D(principal), rate, months, **kwargs)
        s = generate_schedule(terms)
    except EngineValidationError as exc:
        assert exc.code == "NEGATIVE_AMORTIZATION"  # only a too-steep step-up may be refused
        return
    _settles(s, D(principal))
    if structure != "floating":
        assert s.months == months
    with localcontext(ENGINE_CONTEXT):
        assert abs(s.total_payment - (s.total_interest + s.total_principal)) < D("0.000001")
