"""Recording real refinancing outcomes and exporting them for retraining."""

import csv

import pytest

from app.db.database import SessionLocal
from app.ml.datasets import load_real_csv
from app.ml.export_outcomes import export
from app.ml.features import MODEL_FEATURES
from app.services.refinancing_service import ML_NOTE, ml_note
from tests.conftest import register


def analyse(client, auth, loan, rate=7.25):
    r = client.post(f"/api/v1/loans/{loan['id']}/refinancing-analysis", headers=auth, json={"market_rate": rate})
    assert r.status_code == 200, r.text
    return r.json()["prediction_id"]


def put_outcome(client, auth, pid, body):
    return client.put(f"/api/v1/refinancing-analyses/{pid}/outcome", headers=auth, json=body)


def test_outcome_roundtrip_and_label(client, auth, loan):
    pid = analyse(client, auth, loan)
    r = put_outcome(
        client, auth, pid, {"refinanced": True, "realized_net_savings": 610000, "refinanced_on": "2027-03-01"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["worthwhile"] is True  # >= max(25k, 1% of 50L)
    r = put_outcome(client, auth, pid, {"refinanced": True, "realized_net_savings": 20000})
    assert r.json()["worthwhile"] is False  # updated in place; below the 50k threshold
    listed = client.get(f"/api/v1/loans/{loan['id']}/refinancing-analyses", headers=auth).json()
    assert listed[0]["prediction_id"] == pid
    assert listed[0]["outcome"]["realized_net_savings"] == 20000


def test_not_refinanced_has_no_label(client, auth, loan):
    pid = analyse(client, auth, loan)
    r = put_outcome(client, auth, pid, {"refinanced": False, "notes": "Bank would not waive the penalty"})
    assert r.status_code == 200
    assert r.json()["worthwhile"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"refinanced": True},
        {"refinanced": False, "realized_net_savings": 1000},
        {"refinanced": True, "notes": "x" * 501},
    ],
)
def test_outcome_validation(client, auth, loan, body):
    pid = analyse(client, auth, loan)
    r = put_outcome(client, auth, pid, {**body, **({"realized_net_savings": 1} if body.get("notes") else {})})
    assert r.status_code == 400


def test_outcomes_are_owner_only(client, auth, loan):
    pid = analyse(client, auth, loan)
    other = {"Authorization": f"Bearer {register(client)['access_token']}"}
    assert put_outcome(client, other, pid, {"refinanced": False}).status_code == 403
    missing = "00000000-0000-0000-0000-000000000000"
    assert put_outcome(client, auth, missing, {"refinanced": False}).status_code == 404


def test_export_contains_only_refinanced_outcomes_and_numbers(client, auth, loan, tmp_path):
    good, small, skipped = (
        analyse(client, auth, loan, 7.0),
        analyse(client, auth, loan, 7.5),
        analyse(client, auth, loan),
    )
    put_outcome(client, auth, good, {"refinanced": True, "realized_net_savings": 700000})
    put_outcome(client, auth, small, {"refinanced": True, "realized_net_savings": 10000})
    put_outcome(client, auth, skipped, {"refinanced": False})
    out = tmp_path / "real.csv"
    with SessionLocal() as db:
        assert export(db, out) == 2
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# REAL OUTCOMES")
    assert "@" not in text and loan["id"] not in text and good not in text  # no identifiers
    rows = list(csv.DictReader(line for line in text.splitlines() if not line.startswith("#")))
    assert [int(r["refinance_worthwhile"]) for r in rows] == [1, 0]
    assert all(r[f] for r in rows for f in MODEL_FEATURES)
    data = load_real_csv(out, provenance="integration test export of recorded outcomes", min_samples=2, min_per_class=1)
    assert data.kind == "REAL" and len(data) == 2


def test_ml_note_follows_model_metadata():
    assert ml_note({"dataset": {"type": "SYNTHETIC"}}) == ML_NOTE
    note = ml_note({"dataset": {"type": "REAL", "samples": 1200, "provenance": "pilot users 2027"}})
    assert "1200 recorded real refinancing outcomes" in note and "pilot users 2027" in note
    assert "SYNTHETIC" not in note
