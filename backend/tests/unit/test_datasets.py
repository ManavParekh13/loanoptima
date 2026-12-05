"""Dataset loading for the refinancing model (no scikit-learn needed)."""

import csv
from pathlib import Path

import pytest

from app.ml.datasets import (
    LABEL,
    DatasetError,
    generate_synthetic,
    load_real_csv,
    write_csv,
)
from app.ml.features import MODEL_FEATURES

PROVENANCE = "Test fixture: outcomes derived from the engine for unit tests"


def _real_csv(path: Path, rows: int = 60, positives: int = 30, header=None, mutate=None) -> Path:
    synthetic = generate_synthetic(400, seed=7)
    pos = [i for i, y in enumerate(synthetic.y) if y == 1][:positives]
    neg = [i for i, y in enumerate(synthetic.y) if y == 0][: rows - positives]
    with path.open("w", newline="", encoding="utf-8") as fh:
        fh.write("# REAL OUTCOMES test fixture\n")
        w = csv.writer(fh)
        w.writerow(header or [*MODEL_FEATURES, "realized_net_savings", LABEL])
        for i in pos + neg:
            row = [*synthetic.X[i], synthetic.net_savings[i], synthetic.y[i]]
            w.writerow(mutate(row) if mutate else row)
    return path


def test_synthetic_generation_is_seeded_and_engine_labelled():
    a, b = generate_synthetic(50, seed=3), generate_synthetic(50, seed=3)
    assert a.X == b.X and a.y == b.y
    assert a.kind == "SYNTHETIC" and a.seed == 3
    assert set(a.y) <= {0, 1}


def test_real_csv_loads_with_fingerprint(tmp_path):
    data = load_real_csv(_real_csv(tmp_path / "r.csv"), provenance=PROVENANCE, min_samples=50, min_per_class=20)
    assert data.kind == "REAL"
    assert len(data) == 60 and sum(data.y) == 30
    assert len(data.sha256) == 64
    assert data.provenance == PROVENANCE and data.source == "r.csv"


def test_real_data_needs_provenance(tmp_path):
    with pytest.raises(DatasetError, match="provenance"):
        load_real_csv(_real_csv(tmp_path / "r.csv"), provenance="", min_samples=10, min_per_class=5)


def test_synthetic_file_cannot_pass_as_real(tmp_path):
    path = tmp_path / "syn.csv"
    write_csv(generate_synthetic(300, seed=1), path)
    with pytest.raises(DatasetError, match="SYNTHETIC"):
        load_real_csv(path, provenance=PROVENANCE, min_samples=10, min_per_class=5)


def test_missing_columns_are_named(tmp_path):
    path = _real_csv(tmp_path / "r.csv", header=[*MODEL_FEATURES[:-1], "x", "realized_net_savings", LABEL])
    with pytest.raises(DatasetError, match="estimated_interest_saving"):
        load_real_csv(path, provenance=PROVENANCE, min_samples=10, min_per_class=5)


def test_bad_values_report_the_line(tmp_path):
    def corrupt(row):
        row[0] = "abc"
        return row

    with pytest.raises(DatasetError, match="line 3"):
        load_real_csv(_real_csv(tmp_path / "r.csv", mutate=corrupt), provenance=PROVENANCE, min_samples=1)


def test_out_of_range_features_are_rejected(tmp_path):
    def negative_principal(row):
        row[MODEL_FEATURES.index("outstanding_principal")] = -5
        return row

    with pytest.raises(DatasetError, match="line 3"):
        load_real_csv(_real_csv(tmp_path / "r.csv", mutate=negative_principal), provenance=PROVENANCE, min_samples=1)


def test_too_few_examples_or_one_sided_classes_are_refused(tmp_path):
    with pytest.raises(DatasetError, match="at least 200"):
        load_real_csv(_real_csv(tmp_path / "a.csv"), provenance=PROVENANCE)
    with pytest.raises(DatasetError, match="of each"):
        load_real_csv(
            _real_csv(tmp_path / "b.csv", rows=60, positives=5), provenance=PROVENANCE, min_samples=50, min_per_class=20
        )


def test_labels_accept_booleans(tmp_path):
    def as_text(row):
        row[-1] = "true" if row[-1] == 1 else "false"
        return row

    data = load_real_csv(
        _real_csv(tmp_path / "r.csv", mutate=as_text), provenance=PROVENANCE, min_samples=50, min_per_class=20
    )
    assert sum(data.y) == 30
