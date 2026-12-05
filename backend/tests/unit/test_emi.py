from decimal import Decimal

import pytest

from app.engine.emi import calculate_emi, monthly_rate
from app.engine.errors import EngineValidationError
from app.engine.money import D, to_money


@pytest.mark.parametrize(
    ("principal", "rate", "months", "expected"),
    [
        # Reference values cross-checked against the closed-form formula and bank calculators.
        (5_000_000, "8.5", 240, Decimal("43391.16")),
        (1_000_000, "10", 120, Decimal("13215.07")),
        (100_000, "12", 12, Decimal("8884.88")),
        (500_000, "7.5", 60, Decimal("10018.97")),
    ],
)
def test_emi_reference_values(principal, rate, months, expected):
    assert to_money(calculate_emi(principal, rate, months)) == expected


def test_zero_interest_emi_is_principal_over_n():
    assert calculate_emi(120_000, 0, 12) == Decimal(10_000)


def test_one_month_tenure_repays_principal_plus_one_month_interest():
    emi = calculate_emi(100_000, 12, 1)
    assert to_money(emi) == Decimal("101000.00")


def test_monthly_rate_is_annual_over_1200():
    assert monthly_rate(Decimal("12")) == Decimal("0.01")


def test_emi_is_deterministic():
    results = {calculate_emi("3840000", "9.2", 84) for _ in range(50)}
    assert len(results) == 1


def test_float_input_is_converted_via_str():
    assert D(8.5) == Decimal("8.5")
    assert D(0.1) == Decimal("0.1")


@pytest.mark.parametrize(
    ("principal", "rate", "months", "field"),
    [
        (-1, 8, 12, "principal"),
        (0, 8, 12, "principal"),
        (1000, -0.5, 12, "annual_interest_rate"),
        (1000, 101, 12, "annual_interest_rate"),
        (1000, 8, 0, "tenure_months"),
        (1000, 8, 1201, "tenure_months"),
    ],
)
def test_invalid_inputs_rejected(principal, rate, months, field):
    with pytest.raises(EngineValidationError) as exc:
        calculate_emi(principal, rate, months)
    assert exc.value.code == "INVALID_LOAN_PARAMETER"
    assert exc.value.field == field


def test_format_inr_uses_indian_grouping():
    from app.utils.inr import format_inr

    assert format_inr(Decimal("894366.98")) == "₹8,94,367"
    assert format_inr(Decimal("12345678")) == "₹1,23,45,678"
    assert format_inr(999) == "₹999"
    assert format_inr(Decimal("-25000")) == "-₹25,000"
