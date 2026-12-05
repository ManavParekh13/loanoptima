"""ML quality gates: features, invalid input handling, loading, versioning, bounds, metrics, explanations."""

import json
import math
import random
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.engine.amortization import LoanTerms
from app.engine.refinance import RefinanceOffer
from app.ml.features import MODEL_FEATURES, FeatureError, build_features, validate_feature_values
from app.ml.labels import label_rule

sklearn = pytest.importorskip("sklearn", reason="scikit-learn native libs unavailable on this host")

from app.ml.model_registry import ModelRegistry, ModelUnavailableError  # noqa: E402
from app.ml.predict import inr_short, level_for, predict  # noqa: E402

MODEL_DIR = get_settings().model_dir
TERMS = LoanTerms(Decimal(3_840_000), Decimal("9.2"), 84)
OFFER = RefinanceOffer(Decimal("7.6"), processing_fee_percent=Decimal("0.5"), fixed_fees=Decimal(15_000))


@pytest.fixture(scope="module")
def model():
    return ModelRegistry(MODEL_DIR).load()


def test_feature_generation_matches_engine():
    f = build_features(TERMS, OFFER, property_value=Decimal(8_000_000))
    assert list(f.values) == list(MODEL_FEATURES)
    assert f.values["rate_difference"] == pytest.approx(1.6)
    assert f.values["remaining_months"] == 84
    assert f.values["new_emi"] < f.values["current_emi"]
    assert f.values["estimated_refinance_cost"] == pytest.approx(19_200 + 15_000)
    assert f.loan_to_value_ratio == pytest.approx(0.48)


def test_ltv_absent_without_property_value():
    assert build_features(TERMS, OFFER).loan_to_value_ratio is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda v: v.pop("current_emi"),
        lambda v: v.__setitem__("new_emi", None),
        lambda v: v.__setitem__("rate_difference", float("nan")),
        lambda v: v.__setitem__("outstanding_principal", float("inf")),
        lambda v: v.__setitem__("remaining_months", -3),
    ],
)
def test_missing_and_invalid_features_rejected(mutate):
    values = dict(build_features(TERMS, OFFER).values)
    mutate(values)
    with pytest.raises((FeatureError, TypeError)):
        validate_feature_values(values)


def test_model_loads_with_all_artifacts_and_version(model):
    assert model.version == (MODEL_DIR / "LATEST").read_text().strip()
    assert model.features == list(MODEL_FEATURES)
    assert model.metadata["model_version"] == model.version
    assert model.metadata["dataset"]["type"] == "SYNTHETIC"
    for name in ("model.pkl", "scaler.pkl", "feature_config.json", "model_metadata.json"):
        assert (MODEL_DIR / model.version / name).exists()


def test_missing_artifacts_raise(tmp_path: Path):
    (tmp_path / "v0").mkdir()
    (tmp_path / "v0" / "model.pkl").write_bytes(b"")
    reg = ModelRegistry(tmp_path)
    with pytest.raises(ModelUnavailableError):
        reg.load("v0")
    assert reg.is_available() is False
    with pytest.raises(ModelUnavailableError):
        ModelRegistry(tmp_path / "empty").latest_version()


def test_evaluation_metrics_recorded(model):
    ev = model.metadata["evaluation"]
    for algo in ("logistic_regression", "random_forest"):
        for metric in ("accuracy", "precision", "recall", "f1", "roc_auc", "confusion_matrix"):
            assert metric in ev[algo]
        cm = ev[algo]["confusion_matrix"]
        assert len(cm) == 2 and all(len(row) == 2 for row in cm)
    assert model.metadata["selected_model"] in ev
    assert ev[model.metadata["selected_model"]]["roc_auc"] >= 0.8


def test_probability_bounds_across_random_inputs(model):
    rng = random.Random(7)
    for _ in range(150):
        terms = LoanTerms(
            Decimal(rng.randint(100_000, 50_000_000)), Decimal(str(round(rng.uniform(6, 15), 2))), rng.randint(6, 300)
        )
        offer = RefinanceOffer(
            Decimal(str(round(rng.uniform(5, 16), 2))), processing_fee_percent=Decimal(str(round(rng.uniform(0, 2), 2)))
        )
        p = predict(model, build_features(terms, offer))
        assert 0.0 <= p.opportunity_score <= 1.0
        assert not math.isnan(p.opportunity_score)
        assert p.opportunity_level == level_for(p.opportunity_score)


def test_prediction_is_sensible_and_explained(model):
    good = predict(model, build_features(TERMS, OFFER))
    bad = predict(model, build_features(TERMS, RefinanceOffer(Decimal("9.1"), fixed_fees=Decimal(40_000))))
    assert good.opportunity_score > bad.opportunity_score
    assert good.opportunity_level == "HIGH"
    assert good.drivers and all(d.label for d in good.drivers)
    assert good.dataset == "SYNTHETIC"


def test_prediction_is_deterministic(model):
    f = build_features(TERMS, OFFER)
    assert predict(model, f) == predict(model, f)


def test_model_agrees_with_label_rule_on_clear_cases(model):
    f = build_features(TERMS, OFFER)
    assert label_rule(Decimal(str(f.values["estimated_interest_saving"])), TERMS.principal) == 1


def test_inr_formatting():
    assert inr_short(3_840_000) == "₹38.4L"
    assert inr_short(35_000) == "₹35K"
    assert inr_short(-35_000) == "-₹35K"
    assert inr_short(25_000_000) == "₹2.50Cr"


def test_feature_config_is_valid_json():
    cfg = json.loads((MODEL_DIR / (MODEL_DIR / "LATEST").read_text().strip() / "feature_config.json").read_text())
    assert set(cfg["training_means"]) == set(MODEL_FEATURES)
