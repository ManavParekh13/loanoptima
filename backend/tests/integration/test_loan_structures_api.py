"""Frequency, floating-rate, step-up and interest-only loans through the API."""

from tests.conftest import HOME_LOAN


def create(client, auth, **overrides):
    return client.post("/api/v1/loans", json={**HOME_LOAN, **overrides}, headers=auth)


def test_defaults_are_a_fixed_rate_monthly_level_emi_loan(client, auth, loan):
    assert loan["emi_frequency"] == "monthly"
    assert loan["rate_type"] == "fixed" and loan["rate_resets"] == []
    assert loan["repayment_type"] == "amortizing"
    assert loan["summary"]["installment_months"] == 1
    assert loan["summary"]["current_installment"] == loan["summary"]["emi"] == 43391.16


def test_quarterly_loan(client, auth):
    r = create(client, auth, emi_frequency="quarterly")
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["installment_months"] == 3
    assert s["months_to_completion"] == 240
    assert s["next_payment_date"] == "2027-03-05"
    schedule = client.get(f"/api/v1/loans/{r.json()['id']}/amortization", headers=auth).json()
    assert len(schedule["entries"]) == 80


def test_tenure_must_fit_the_frequency(client, auth):
    r = create(client, auth, emi_frequency="quarterly", tenure_months=241)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_LOAN_PARAMETER"


def test_floating_rate_resets_change_the_schedule(client, auth):
    r = create(
        client,
        auth,
        rate_type="floating",
        reset_policy="keep_emi",
        rate_resets=[{"effective_date": "2029-01-01", "annual_interest_rate": 9.5}],
    )
    assert r.status_code == 201, r.text
    loan = r.json()
    assert loan["rate_resets"] == [{"effective_date": "2029-01-01", "annual_interest_rate": 9.5}]
    assert loan["summary"]["months_to_completion"] > 240  # keep_emi: tenure stretches
    calc = client.get(f"/api/v1/loans/{loan['id']}/amortization", headers=auth).json()
    rows = calc["entries"]
    first_new = next(row for row in rows if row["payment_date"] >= "2029-01-01")
    before = rows[rows.index(first_new) - 1]
    assert (
        first_new["interest_component"] / first_new["opening_balance"]
        > before["interest_component"] / before["opening_balance"]
    )


def test_resets_need_a_floating_loan_and_unique_dates(client, auth):
    reset = {"effective_date": "2029-01-01", "annual_interest_rate": 9.5}
    assert create(client, auth, rate_resets=[reset]).status_code == 400
    assert create(client, auth, rate_type="floating", rate_resets=[reset, reset]).status_code == 400


def test_step_up_loan(client, auth):
    r = create(client, auth, repayment_type="step_up", step_up_percent=2)
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["emi"] < 43391.16  # starts below the level EMI
    assert s["months_to_completion"] == 240


def test_too_steep_step_up_is_a_400_on_the_right_field(client, auth):
    r = create(client, auth, repayment_type="step_up", step_up_percent=8)
    assert r.status_code == 400
    assert r.json()["error"]["field"] == "step_up_percent"


def test_interest_only_loan(client, auth):
    r = create(client, auth, repayment_type="interest_only", interest_only_months=24)
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["current_installment"] == 35416.67  # 50L x 8.5% / 12
    assert s["emi"] > 43391.16  # repaid over 216 months afterwards
    assert s["months_to_completion"] == 240


def test_structure_fields_must_match_repayment_type(client, auth):
    assert create(client, auth, step_up_percent=2).status_code == 400
    assert create(client, auth, repayment_type="interest_only").status_code == 400
    assert create(client, auth, repayment_type="interest_only", interest_only_months=240).status_code == 400


def test_update_switches_structure_and_recomputes(client, auth, loan):
    r = client.put(
        f"/api/v1/loans/{loan['id']}",
        headers=auth,
        json={"emi_frequency": "half_yearly", "repayment_type": "step_up", "step_up_percent": 1},
    )
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["installment_months"] == 6
    bad = client.put(
        f"/api/v1/loans/{loan['id']}",
        headers=auth,
        json={"rate_resets": [{"effective_date": "2030-01-01", "annual_interest_rate": 9}]},
    )
    assert bad.status_code == 400


def test_scenarios_and_optimizer_on_a_quarterly_floating_loan(client, auth):
    loan = create(
        client,
        auth,
        emi_frequency="quarterly",
        rate_type="floating",
        rate_resets=[{"effective_date": "2028-06-01", "annual_interest_rate": 9.25}],
        reset_policy="keep_tenure",
    ).json()
    r = client.post(
        f"/api/v1/loans/{loan['id']}/scenarios",
        headers=auth,
        json={"name": "Prepay", "scenario_type": "monthly_prepayment", "parameters": {"amount": 10000}},
    )
    assert r.status_code == 201, r.text
    assert r.json()["comparison"]["interest_saved"] > 0
    opt = client.post(
        f"/api/v1/loans/{loan['id']}/optimize", headers=auth, json={"monthly_budget": 10000, "market_rate": 7.5}
    )
    assert opt.status_code == 200, opt.text
    refi = client.post(f"/api/v1/loans/{loan['id']}/refinancing-analysis", headers=auth, json={"market_rate": 7.5})
    assert refi.status_code == 200, refi.text


def test_quarterly_reset_applies_from_the_installment_covering_its_date(client, auth):
    # Installments fall on 5 Mar / 5 Jun / ...; the one paid 5 Mar 2029 covers Dec-Mar,
    # so a reset effective 1 Apr 2029 first shows in the installment paid 5 Jun 2029.
    loan = create(
        client,
        auth,
        emi_frequency="quarterly",
        rate_type="floating",
        rate_resets=[{"effective_date": "2029-04-01", "annual_interest_rate": 9.75}],
    ).json()
    rows = client.get(f"/api/v1/loans/{loan['id']}/amortization", headers=auth).json()["entries"]
    by_date = {row["payment_date"]: row for row in rows}

    def quarterly_rate(row):
        return round(row["interest_component"] / row["opening_balance"] * 4 * 100, 2)

    assert quarterly_rate(by_date["2029-03-05"]) == 8.5
    assert quarterly_rate(by_date["2029-06-05"]) == 9.75
