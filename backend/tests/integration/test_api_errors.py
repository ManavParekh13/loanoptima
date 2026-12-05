import uuid

import pytest

from app.main import app
from tests.conftest import HOME_LOAN, register


def _assert_error(r, status, code=None):
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == {"error"}
    err = body["error"]
    assert err["request_id"] and err["message"]
    if code:
        assert err["code"] == code
    assert "Traceback" not in r.text
    return err


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"principal": -1}, "Principal must be greater than zero"),
        ({"principal": 0}, "Principal must be greater than zero"),
        ({"annual_interest_rate": -0.5}, "Interest rate must be greater than or equal to zero"),
        ({"annual_interest_rate": 150}, "Interest rate must not exceed 100"),
        ({"tenure_months": 0}, "Tenure must be at least 1 month"),
        ({"outstanding_principal": 6000000}, "Outstanding principal must not exceed the original principal"),
        ({"remaining_months": 300}, "Remaining tenure must not exceed the original tenure"),
        ({"start_date": "1800-01-01"}, "Start date must be between 1950-01-01 and 2100-12-31"),
        ({"principal": 1000.123}, "Principal must have at most 2 decimal places"),
    ],
)
def test_invalid_loan_parameters_return_400(client, auth, patch, message):
    r = client.post("/api/v1/loans", json={**HOME_LOAN, **patch}, headers=auth)
    err = _assert_error(r, 400, "INVALID_LOAN_PARAMETER")
    assert err["message"] == message


def test_invalid_date_format(client, auth):
    r = client.post("/api/v1/loans", json={**HOME_LOAN, "start_date": "2026-13-45"}, headers=auth)
    err = _assert_error(r, 400, "VALIDATION_ERROR")
    assert err["field"] == "start_date"


def test_missing_field(client, auth):
    body = {k: v for k, v in HOME_LOAN.items() if k != "principal"}
    err = _assert_error(client.post("/api/v1/loans", json=body, headers=auth), 400, "VALIDATION_ERROR")
    assert err["field"] == "principal"


def test_malformed_json(client, auth):
    r = client.post("/api/v1/loans", content=b"{not json", headers={**auth, "Content-Type": "application/json"})
    _assert_error(r, 400)


def test_emi_below_interest_rejected(client, auth):
    r = client.post("/api/v1/loans", json={**HOME_LOAN, "emi": 1000}, headers=auth)
    _assert_error(r, 400, "NEGATIVE_AMORTIZATION")


def test_prepayment_exceeding_outstanding_rejected(client, auth, loan):
    r = client.post(
        f"/api/v1/loans/{loan['id']}/scenarios",
        headers=auth,
        json={"scenario_type": "one_time_prepayment", "parameters": {"amount": 9_000_000, "period": 1}},
    )
    _assert_error(r, 400, "PREPAYMENT_EXCEEDS_OUTSTANDING")


@pytest.mark.parametrize(
    ("kind", "params", "code"),
    [
        ("monthly_prepayment", {}, "INVALID_SCENARIO_PARAMETER"),
        ("monthly_prepayment", {"amount": "abc"}, "INVALID_SCENARIO_PARAMETER"),
        ("monthly_prepayment", {"amount": -10}, "INVALID_PREPAYMENT"),
        ("tenure_reduction", {"target_months": 500}, "INVALID_SCENARIO_PARAMETER"),
        ("rate_change", {"new_rate": -1}, "INVALID_RATE_CHANGE"),
        ("emi_increase", {"percent": {"nested": 1}}, "INVALID_SCENARIO_PARAMETER"),
    ],
)
def test_invalid_scenarios(client, auth, loan, kind, params, code):
    r = client.post(
        f"/api/v1/loans/{loan['id']}/scenarios", headers=auth, json={"scenario_type": kind, "parameters": params}
    )
    _assert_error(r, 400, code)


def test_unknown_scenario_type(client, auth, loan):
    r = client.post(
        f"/api/v1/loans/{loan['id']}/scenarios", headers=auth, json={"scenario_type": "lottery", "parameters": {}}
    )
    _assert_error(r, 400, "VALIDATION_ERROR")


def test_invalid_scenario_does_not_persist(client, auth, loan):
    client.post(
        f"/api/v1/loans/{loan['id']}/scenarios",
        headers=auth,
        json={"scenario_type": "monthly_prepayment", "parameters": {"amount": -1}},
    )
    assert client.get(f"/api/v1/loans/{loan['id']}/scenarios", headers=auth).json()["items"] == []


def test_auth_required(client, loan):
    _assert_error(client.get("/api/v1/loans"), 401, "AUTH_REQUIRED")
    _assert_error(client.get(f"/api/v1/loans/{loan['id']}"), 401, "AUTH_REQUIRED")


def test_invalid_token(client):
    r = client.get("/api/v1/loans", headers={"Authorization": "Bearer not.a.jwt"})
    _assert_error(r, 401, "INVALID_TOKEN")


def test_bad_login(client):
    register(client, "a@example.com")
    _assert_error(
        client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "wrong-pass1"}),
        401,
        "INVALID_CREDENTIALS",
    )
    _assert_error(
        client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "x1x1x1x1"}),
        401,
        "INVALID_CREDENTIALS",
    )


def test_duplicate_email(client):
    register(client, "dup@example.com")
    r = client.post("/api/v1/auth/register", json={"email": "Dup@Example.com", "password": "an0ther-pass"})
    _assert_error(r, 409, "EMAIL_TAKEN")


@pytest.mark.parametrize("pw", ["short1", "allletters", "12345678901"])
def test_weak_passwords(client, pw):
    _assert_error(
        client.post("/api/v1/auth/register", json={"email": "w@example.com", "password": pw}), 400, "INVALID_PASSWORD"
    )


def test_user_cannot_access_another_users_loan_or_scenario(client, auth, loan):
    sc = client.post(
        f"/api/v1/loans/{loan['id']}/scenarios",
        headers=auth,
        json={"scenario_type": "emi_increase", "parameters": {"percent": 5}},
    ).json()
    other = {"Authorization": f"Bearer {register(client)['access_token']}"}
    lid, sid = loan["id"], sc["id"]
    for method, url in [
        ("get", f"/api/v1/loans/{lid}"),
        ("put", f"/api/v1/loans/{lid}"),
        ("delete", f"/api/v1/loans/{lid}"),
        ("post", f"/api/v1/loans/{lid}/calculate"),
        ("get", f"/api/v1/loans/{lid}/amortization"),
        ("get", f"/api/v1/loans/{lid}/scenarios"),
        ("post", f"/api/v1/loans/{lid}/optimize"),
        ("get", f"/api/v1/scenarios/{sid}"),
        ("delete", f"/api/v1/scenarios/{sid}"),
    ]:
        kwargs = {"json": {"name": "hijack"}} if method == "put" else {}
        r = getattr(client, method)(url, headers=other, **kwargs)
        _assert_error(r, 403)
    r = client.post(f"/api/v1/loans/{lid}/refinancing-analysis", headers=other, json={"market_rate": 7})
    _assert_error(r, 403)
    assert client.get("/api/v1/loans", headers=other).json()["total"] == 0
    # Owner still has everything
    assert client.get(f"/api/v1/loans/{lid}", headers=auth).json()["name"] == "Home loan"


def test_not_found(client, auth):
    _assert_error(client.get(f"/api/v1/loans/{uuid.uuid4()}", headers=auth), 404, "LOAN_NOT_FOUND")
    _assert_error(client.get(f"/api/v1/scenarios/{uuid.uuid4()}", headers=auth), 404, "SCENARIO_NOT_FOUND")
    _assert_error(client.get("/api/v1/does-not-exist"), 404, "NOT_FOUND")
    _assert_error(client.get("/api/v1/loans/not-a-uuid", headers=auth), 400, "VALIDATION_ERROR")


def test_update_rejects_inconsistent_state(client, auth, loan):
    r = client.put(f"/api/v1/loans/{loan['id']}", headers=auth, json={"remaining_months": 500})
    _assert_error(r, 400, "INVALID_LOAN_PARAMETER")
    r = client.put(f"/api/v1/loans/{loan['id']}", headers=auth, json={"outstanding_principal": 9_000_000})
    _assert_error(r, 400, "INVALID_LOAN_PARAMETER")
    r = client.put(f"/api/v1/loans/{loan['id']}", headers=auth, json={"name": None})
    _assert_error(r, 400, "INVALID_LOAN_PARAMETER")
    # unchanged
    assert client.get(f"/api/v1/loans/{loan['id']}", headers=auth).json()["remaining_months"] == 240


def test_optimize_validation(client, auth, loan):
    r = client.post(f"/api/v1/loans/{loan['id']}/optimize", headers=auth, json={"monthly_budget": -5})
    _assert_error(r, 400, "VALIDATION_ERROR")


def test_unhandled_errors_hide_internals(client, auth, loan, monkeypatch):
    from app.services import optimization_service

    def boom(*a, **k):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(optimization_service, "run", boom)
    with pytest.MonkeyPatch.context():
        from fastapi.testclient import TestClient

        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.post(f"/api/v1/loans/{loan['id']}/optimize", headers=auth, json={})
    err = _assert_error(r, 500, "INTERNAL_ERROR")
    assert "secret" not in r.text and err["message"] == "An unexpected error occurred"
