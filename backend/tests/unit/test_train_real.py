"""End-to-end training on a REAL-typed dataset. Needs scikit-learn's compiled
ensemble module, so it runs in Linux CI / Docker and is skipped where the host
blocks those native libraries."""

import json

import pytest

pytest.importorskip("sklearn.ensemble", reason="scikit-learn native libs unavailable on this host")

from app.ml.datasets import generate_synthetic, load_real_csv, write_csv  # noqa: E402
from app.ml.model_registry import ModelRegistry  # noqa: E402
from app.ml.train import main, train  # noqa: E402


def test_training_on_real_data_records_provenance_and_fingerprint(tmp_path):
    path = tmp_path / "outcomes.csv"
    write_csv(generate_synthetic(300, seed=11), path)
    # Re-label the file as real outcomes for the test (a real export carries no SYNTHETIC marker).
    path.write_text("\n".join(path.read_text(encoding="utf-8").splitlines()[1:]) + "\n", encoding="utf-8")
    data = load_real_csv(path, provenance="unit test: engine-labelled rows standing in for outcomes")
    meta = train(tmp_path / "models", seed=11, version="refinance-real-test", data=data)
    assert meta["dataset"]["type"] == "REAL"
    assert meta["dataset"]["sha256"] == data.sha256
    assert "seed" not in meta["dataset"]
    loaded = ModelRegistry(tmp_path / "models").load()
    assert loaded.version == "refinance-real-test"
    assert loaded.metadata["dataset"]["provenance"].startswith("unit test")


def test_cli_refuses_real_training_without_provenance(tmp_path, capsys):
    path = tmp_path / "outcomes.csv"
    write_csv(generate_synthetic(50, seed=1), path)
    with pytest.raises(SystemExit):
        main(["--data", str(path), "--out", str(tmp_path / "m")])
    assert "provenance" in capsys.readouterr().err


def test_synthetic_default_is_unchanged(tmp_path):
    meta = train(tmp_path, samples=400, seed=42, version="v")
    assert meta["dataset"]["type"] == "SYNTHETIC" and meta["dataset"]["seed"] == 42
    assert json.loads((tmp_path / "v" / "model_metadata.json").read_text())["dataset"]["samples"] == 400
