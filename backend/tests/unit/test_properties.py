"""Property-based tests for the mandatory financial invariants (spec section 13)."""

from decimal import Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.engine.amortization import EmiChange, LoanTerms, generate_schedule
from app.engine.money import ZERO
from app.engine.prepayment import MonthlyPrepayment, OneTimePrepayment

TOL = Decimal("0.01")

principals = st.integers(min_value=1_000, max_value=50_000_000).map(Decimal)
rates = st.decimals(min_value=0, max_value=30, places=2, allow_nan=False, allow_infinity=False)
tenures = st.integers(min_value=1, max_value=360)

PROFILE = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@PROFILE
@given(principals, rates, tenures)
def test_schedule_invariants(p, r, n):
    s = generate_schedule(LoanTerms(p, r, n))
    for i in s.installments:
        assert i.opening_balance >= ZERO
        assert i.closing_balance >= ZERO
        assert i.principal_component >= ZERO
        assert i.interest_component >= ZERO
    assert s.final_balance == ZERO
    assert s.months == n


@PROFILE
@given(principals, rates, tenures, st.decimals(min_value="0.01", max_value=5, places=2))
def test_property1_rate_monotonicity(p, r, n, bump):
    low = generate_schedule(LoanTerms(p, r, n))
    high = generate_schedule(LoanTerms(p, r + bump, n))
    assert high.total_interest >= low.total_interest


@PROFILE
@given(
    principals,
    rates,
    st.integers(min_value=2, max_value=360),
    st.integers(min_value=1, max_value=200_000).map(Decimal),
    st.integers(min_value=1, max_value=360),
)
def test_property2_prepayment_never_increases_interest(p, r, n, extra, period):
    base = generate_schedule(LoanTerms(p, r, n))
    lump = generate_schedule(LoanTerms(p, r, n), prepayments=OneTimePrepayment(extra, period))
    monthly = generate_schedule(LoanTerms(p, r, n), prepayments=MonthlyPrepayment(extra))
    assert lump.total_interest <= base.total_interest
    assert monthly.total_interest <= base.total_interest


@PROFILE
@given(
    principals, rates, st.integers(min_value=2, max_value=360), st.decimals(min_value="1.001", max_value=3, places=3)
)
def test_property3_emi_acceleration_never_increases_tenure(p, r, n, factor):
    base = generate_schedule(LoanTerms(p, r, n))
    faster = generate_schedule(LoanTerms(p, r, n), emi_changes=[EmiChange(1, factor)])
    assert faster.months <= base.months


@PROFILE
@given(principals, rates, tenures, st.integers(min_value=0, max_value=1_000_000).map(Decimal))
def test_property4_balance_never_negative(p, r, n, extra):
    plan = MonthlyPrepayment(extra) if extra > 0 else None
    s = generate_schedule(LoanTerms(p, r, n), prepayments=plan)
    assert all(i.closing_balance >= ZERO and i.opening_balance >= ZERO for i in s.installments)


@PROFILE
@given(principals, rates, tenures, st.integers(min_value=0, max_value=500_000).map(Decimal))
def test_property5_principal_conservation(p, r, n, extra):
    plan = OneTimePrepayment(extra, 1) if extra > 0 else None
    s = generate_schedule(LoanTerms(p, r, n), prepayments=plan)
    repaid = sum((i.principal_component + i.prepayment for i in s.installments), ZERO)
    assert abs(repaid - p) <= TOL
    assert abs(s.total_principal - p) <= TOL


@PROFILE
@given(principals, rates, tenures)
def test_determinism(p, r, n):
    assert generate_schedule(LoanTerms(p, r, n)) == generate_schedule(LoanTerms(p, r, n))
