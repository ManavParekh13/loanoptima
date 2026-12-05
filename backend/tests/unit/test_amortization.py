from datetime import date
from decimal import Decimal, localcontext

import pytest

from app.engine.amortization import EmiChange, LoanTerms, RateChange, generate_schedule
from app.engine.errors import EngineValidationError
from app.engine.money import ENGINE_CONTEXT, ZERO, to_money
from app.engine.prepayment import AnnualPrepayment, MonthlyPrepayment, OneTimePrepayment

HOME = LoanTerms(Decimal(5_000_000), Decimal("8.5"), 240, date(2027, 1, 5))


def test_baseline_schedule_shape_and_first_row():
    s = generate_schedule(HOME)
    assert s.months == 240
    first = s.installments[0].rounded()
    assert first["opening_balance"] == Decimal("5000000.00")
    assert first["emi"] == Decimal("43391.16")
    assert first["interest_component"] == Decimal("35416.67")
    assert first["principal_component"] == Decimal("7974.50")
    assert first["closing_balance"] == Decimal("4992025.50")
    assert first["payment_date"] == date(2027, 1, 5)
    assert s.installments[-1].payment_date == date(2046, 12, 5)


def test_baseline_totals():
    s = generate_schedule(HOME)
    assert to_money(s.total_interest) == Decimal("5413878.80")
    assert to_money(s.total_principal) == Decimal("5000000.00")
    assert s.final_balance == ZERO


def test_schedule_invariants_hold_every_row():
    s = generate_schedule(HOME, prepayments=MonthlyPrepayment(Decimal(7_500)))
    prev_closing = HOME.principal
    with localcontext(ENGINE_CONTEXT):  # re-derive at the engine's precision
        for inst in s.installments:
            assert inst.opening_balance == prev_closing
            assert inst.opening_balance >= 0
            assert inst.closing_balance >= 0
            assert inst.interest_component >= 0
            assert inst.principal_component >= 0
            assert inst.prepayment >= 0
            assert inst.closing_balance == inst.opening_balance - inst.principal_component - inst.prepayment
            assert inst.total_payment == inst.interest_component + inst.principal_component + inst.prepayment
            prev_closing = inst.closing_balance
    assert s.final_balance == ZERO


def test_zero_interest_loan():
    s = generate_schedule(LoanTerms(Decimal(1200), Decimal(0), 12))
    assert s.months == 12
    assert s.total_interest == ZERO
    assert all(i.principal_component == Decimal(100) for i in s.installments)


def test_one_month_tenure():
    s = generate_schedule(LoanTerms(Decimal(100_000), Decimal(12), 1))
    assert s.months == 1
    assert to_money(s.total_interest) == Decimal("1000.00")
    assert s.final_balance == ZERO


def test_high_principal_amount():
    s = generate_schedule(LoanTerms(Decimal("9999999999.99"), Decimal("9"), 360))
    assert s.months == 360
    assert abs(s.total_principal - Decimal("9999999999.99")) < Decimal("0.01")


def test_full_prepayment_equal_to_balance_closes_loan():
    after_first = generate_schedule(HOME).installments[0].closing_balance
    s = generate_schedule(HOME, prepayments=OneTimePrepayment(after_first, 1))
    assert s.months == 1
    assert s.final_balance == ZERO


def test_prepayment_greater_than_balance_is_capped():
    s = generate_schedule(HOME, prepayments=OneTimePrepayment(Decimal(10_000_000), 1))
    assert s.months == 1
    assert s.installments[0].prepayment < Decimal(5_000_000)
    assert to_money(s.total_principal) == Decimal("5000000.00")


def test_emi_greater_than_balance_closes_early():
    s = generate_schedule(LoanTerms(Decimal(10_000), Decimal(10), 12), emi_override=Decimal(50_000))
    assert s.months == 1
    assert s.installments[0].total_payment < Decimal(50_000)


def test_annual_prepayment_in_march_uses_calendar_month():
    s = generate_schedule(HOME, prepayments=AnnualPrepayment(Decimal(50_000), month=3))
    paid = [i for i in s.installments if i.prepayment > 0]
    assert paid and all(i.payment_date.month == 3 for i in paid)


def test_annual_prepayment_without_dates_every_12th_period():
    terms = LoanTerms(Decimal(1_000_000), Decimal(9), 120)
    s = generate_schedule(terms, prepayments=AnnualPrepayment(Decimal(50_000), start_period=12))
    assert [i.period for i in s.installments if i.prepayment > 0][:3] == [12, 24, 36]


def test_rate_change_keep_emi_shortens_tenure():
    s = generate_schedule(HOME, rate_changes=[RateChange(1, Decimal("7.5"))])
    assert s.months < 240
    assert s.initial_emi == generate_schedule(HOME).initial_emi


def test_rate_change_keep_tenure_recomputes_emi():
    s = generate_schedule(HOME, rate_changes=[RateChange(13, Decimal("7.5"), "keep_tenure")])
    assert s.months == 240
    assert s.installments[12].emi < s.installments[11].emi


def test_rate_increase_keep_emi_that_cannot_cover_interest_is_rejected():
    with pytest.raises(EngineValidationError) as exc:
        generate_schedule(HOME, rate_changes=[RateChange(1, Decimal(20))])
    assert exc.value.code == "NEGATIVE_AMORTIZATION"


def test_emi_step_up_reduces_tenure():
    s = generate_schedule(HOME, emi_changes=[EmiChange(1, Decimal("1.1"))])
    assert s.months < 240


def test_contractual_emi_too_small_is_rejected():
    with pytest.raises(EngineValidationError):
        generate_schedule(LoanTerms(Decimal(1_000_000), Decimal(12), 120, emi=Decimal(5_000)))


def test_duplicate_rate_change_period_rejected():
    with pytest.raises(EngineValidationError):
        generate_schedule(HOME, rate_changes=[RateChange(2, Decimal(8)), RateChange(2, Decimal(7))])


def test_month_end_dates_are_clamped():
    s = generate_schedule(LoanTerms(Decimal(10_000), Decimal(10), 3, date(2027, 1, 31)))
    assert [i.payment_date for i in s.installments] == [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)]


def test_identical_inputs_identical_outputs():
    a = generate_schedule(HOME, prepayments=MonthlyPrepayment(Decimal(5_000)))
    b = generate_schedule(HOME, prepayments=MonthlyPrepayment(Decimal(5_000)))
    assert a == b
