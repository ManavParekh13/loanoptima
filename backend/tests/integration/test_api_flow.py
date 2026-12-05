"""End-to-end flow from the spec (section 15):

register -> create ₹50L loan (8.5%, 20y) -> baseline -> scenarios (₹10K monthly
prepayment, EMI +10%) -> optimization ranks strategies -> ML + deterministic
refinancing analysis.
"""

from tests.conftest import HOME_LOAN, register


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "healthy"}


def test_ready_reports_database(client):
    r = client.get("/api/v1/ready")
    assert r.status_code == 200
    assert r.json()["database"] == "ok"


def test_full_user_flow(client):
    reg = register(client, "flow@example.com")
    assert reg["token_type"] == "bearer" and reg["user"]["email"] == "flow@example.com"
    login = client.post("/api/v1/auth/login", json={"email": "FLOW@example.com", "password": "s3cure-pass!"})
    assert login.status_code == 200
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=h).json()["email"] == "flow@example.com"

    # Loan
    r = client.post("/api/v1/loans", json=HOME_LOAN, headers=h)
    assert r.status_code == 201, r.text
    loan = r.json()
    assert loan["outstanding_principal"] == 5000000
    assert loan["remaining_months"] == 240
    assert loan["summary"]["emi"] == 43391.16
    assert loan["summary"]["next_payment_date"] == "2027-01-05"
    lid = loan["id"]

    # Baseline calculation is deterministic and cached on repeat
    c1 = client.post(f"/api/v1/loans/{lid}/calculate", headers=h).json()
    c2 = client.post(f"/api/v1/loans/{lid}/calculate", headers=h).json()
    assert c1["metrics"]["emi"] == 43391.16
    assert c1["metrics"]["total_interest"] == 5413878.80
    assert c1["metrics"]["months_to_completion"] == 240
    assert c1["cached"] is False and c2["cached"] is True
    assert c1["calculation_id"] == c2["calculation_id"]
    assert c1["metrics"] == c2["metrics"]

    # Amortization
    am = client.get(f"/api/v1/loans/{lid}/amortization", headers=h).json()
    assert len(am["entries"]) == 240
    first, last = am["entries"][0], am["entries"][-1]
    assert first["interest_component"] == 35416.67 and first["principal_component"] == 7974.50
    assert last["closing_balance"] == 0
    assert abs(last["cumulative_principal"] - 5000000) < 0.01

    # Scenarios
    s1 = client.post(
        f"/api/v1/loans/{lid}/scenarios",
        headers=h,
        json={"name": "₹10K monthly", "scenario_type": "monthly_prepayment", "parameters": {"amount": 10000}},
    )
    s2 = client.post(
        f"/api/v1/loans/{lid}/scenarios",
        headers=h,
        json={"scenario_type": "emi_increase", "parameters": {"percent": 10}},
    )
    assert s1.status_code == 201 and s2.status_code == 201, (s1.text, s2.text)
    assert s1.json()["comparison"]["interest_saved"] > 0
    assert s2.json()["comparison"]["tenure_reduction"] > 0
    assert s2.json()["name"] == "Emi Increase"

    lst = client.get(f"/api/v1/loans/{lid}/scenarios", headers=h).json()
    # The baseline scenario created by /calculate + the two new ones
    assert {i["scenario_type"] for i in lst["items"]} == {"baseline", "monthly_prepayment", "emi_increase"}
    assert lst["baseline"]["total_interest"] == 5413878.80

    one = client.get(f"/api/v1/scenarios/{s1.json()['id']}", headers=h).json()
    assert len(one["schedule"]) == one["metrics"]["months_to_completion"]
    assert one["metrics"] == s1.json()["metrics"]

    # Optimization
    opt = client.post(
        f"/api/v1/loans/{lid}/optimize",
        headers=h,
        json={"monthly_budget": 10000, "lump_sum_available": 200000, "market_rate": 7.6, "save_recommendation": True},
    )
    assert opt.status_code == 200, opt.text
    body = opt.json()
    assert body["recommended"]["rank"] == 1
    assert body["recommended"]["scenario_type"] != "baseline"
    assert body["saved_scenario_id"]
    scores = [x["score"] for x in body["ranked"]]
    assert scores == sorted(scores, reverse=True)
    assert "disclaimer" in body and "financial advice" in body["disclaimer"]
    saved = client.get(f"/api/v1/scenarios/{body['saved_scenario_id']}", headers=h)
    assert saved.status_code == 200
    assert saved.json()["comparison"]["net_savings"] == body["recommended"]["comparison"]["net_savings"]

    # Refinancing
    ref = client.post(
        f"/api/v1/loans/{lid}/refinancing-analysis",
        headers=h,
        json={"market_rate": 7.6, "processing_fee_percent": 0.5, "fixed_fees": 10000},
    )
    assert ref.status_code == 200, ref.text
    rb = ref.json()
    assert rb["net_savings"] < rb["gross_interest_saving"]
    assert rb["new_emi"] < rb["current_emi"]
    assert rb["worthwhile"] is True
    if rb["ml"]["available"]:
        assert 0 <= rb["ml"]["opportunity_score"] <= 1
        assert rb["ml"]["training_data"] == "SYNTHETIC"
        assert rb["ml"]["drivers"]

    # Update -> stale cache recomputed
    up = client.put(f"/api/v1/loans/{lid}", headers=h, json={"annual_interest_rate": 9})
    assert up.status_code == 200 and up.json()["summary"]["emi"] > 43391.16
    c3 = client.post(f"/api/v1/loans/{lid}/calculate", headers=h).json()
    assert c3["cached"] is False and c3["metrics"]["total_interest"] > 5413878.80

    # Delete
    assert client.delete(f"/api/v1/scenarios/{s2.json()['id']}", headers=h).status_code == 204
    assert client.get(f"/api/v1/scenarios/{s2.json()['id']}", headers=h).status_code == 404
    assert client.delete(f"/api/v1/loans/{lid}", headers=h).status_code == 204
    assert client.get(f"/api/v1/loans/{lid}", headers=h).status_code == 404
    assert client.get(f"/api/v1/scenarios/{s1.json()['id']}", headers=h).status_code == 404


def test_loan_in_progress_uses_outstanding_and_remaining(client, auth):
    body = {
        **HOME_LOAN,
        "outstanding_principal": 3840000,
        "remaining_months": 84,
        "annual_interest_rate": 9.2,
        "start_date": "2016-01-10",
    }
    r = client.post("/api/v1/loans", json=body, headers=auth)
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["months_to_completion"] == 84
    # 240 - 84 = 156 installments paid; next is the 157th
    assert s["next_payment_date"] == "2029-02-10"


def test_existing_emi_is_respected(client, auth):
    body = {**HOME_LOAN, "emi": 50000}
    r = client.post("/api/v1/loans", json=body, headers=auth)
    assert r.status_code == 201
    assert r.json()["summary"]["emi"] == 50000
    assert r.json()["summary"]["months_to_completion"] < 240


def test_list_pagination(client, auth):
    for i in range(3):
        client.post("/api/v1/loans", json={**HOME_LOAN, "name": f"L{i}"}, headers=auth)
    page = client.get("/api/v1/loans?limit=2&offset=0", headers=auth).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    rest = client.get("/api/v1/loans?limit=2&offset=2", headers=auth).json()
    assert len(rest["items"]) == 1


def test_all_scenario_types_via_api(client, auth, loan):
    lid = loan["id"]
    cases = [
        ("baseline", {}),
        ("monthly_prepayment", {"amount": 5000}),
        ("annual_prepayment", {"amount": 50000, "month": 3}),
        ("one_time_prepayment", {"amount": 200000, "period": 18}),
        ("emi_increase", {"percent": 10}),
        ("tenure_reduction", {"target_months": 180}),
        ("rate_change", {"new_rate": 7.5, "mode": "keep_tenure"}),
        ("refinancing", {"new_rate": 7.5, "processing_fee_percent": 0.5, "fixed_fees": 10000}),
    ]
    for kind, params in cases:
        r = client.post(
            f"/api/v1/loans/{lid}/scenarios", headers=auth, json={"scenario_type": kind, "parameters": params}
        )
        assert r.status_code == 201, (kind, r.text)
