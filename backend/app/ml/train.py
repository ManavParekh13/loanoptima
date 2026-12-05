"""Train the refinancing opportunity model.

    python -m app.ml.train --out ../ml/models --samples 6000 --seed 42           # synthetic (default)
    python -m app.ml.train --data outcomes.csv --provenance "..." --version refinance-v2   # real outcomes

DATA GOVERNANCE. The shipped model is trained on SYNTHETIC data: loans and
offers sampled from documented ranges, each labelled by the deterministic
engine (refinance_worthwhile = net_savings >= max(25,000, 1% of outstanding)).
Its metrics measure agreement with that rule, nothing about real borrowers.

Real outcomes recorded through the API can be exported with
``python -m app.ml.export_outcomes`` and trained on with ``--data``. That path
demands a provenance statement, validates the schema and ranges, needs enough
examples of both classes, and records the dataset type, size and SHA-256 in
the model metadata, so every prediction states what it was trained on.

Pipeline: dataset -> train/test split -> train (LogisticRegression,
RandomForest) -> evaluate -> select -> serialize (model.pkl, scaler.pkl,
feature_config.json, model_metadata.json).
"""

from __future__ import annotations

import argparse
import json
import platform
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from app.ml.datasets import (
    MIN_PER_CLASS,
    MIN_REAL_SAMPLES,
    Dataset,
    DatasetError,
    generate_synthetic,
    load_real_csv,
    write_csv,
)
from app.ml.features import MODEL_FEATURES

SIMPLICITY_MARGIN = 0.01  # RF must beat LR's ROC-AUC by this much to be chosen


def _metrics(y_true: np.ndarray, proba: np.ndarray) -> dict[str, object]:
    pred = (proba >= 0.5).astype(int)
    return {
        "accuracy": round(float(accuracy_score(y_true, pred)), 4),
        "precision": round(float(precision_score(y_true, pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, proba)), 4),
        "confusion_matrix": confusion_matrix(y_true, pred).tolist(),
    }


def train(
    out_dir: Path,
    samples: int = 6000,
    seed: int = 42,
    version: str = "refinance-v1",
    dataset_csv: Path | None = None,
    data: Dataset | None = None,
) -> dict[str, object]:
    data = data if data is not None else generate_synthetic(samples, seed)
    X = np.array(data.X, dtype=float)
    y = np.array(data.y, dtype=int)
    if dataset_csv is not None and data.kind == "SYNTHETIC":
        write_csv(data, dataset_csv)

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=seed, stratify=y)
    scaler = StandardScaler().fit(X_train)
    Xs_train, Xs_test = scaler.transform(X_train), scaler.transform(X_test)

    candidates = {
        "logistic_regression": LogisticRegression(max_iter=2000, class_weight="balanced", random_state=seed),
        "random_forest": RandomForestClassifier(
            n_estimators=200, max_depth=8, min_samples_leaf=5, class_weight="balanced", random_state=seed, n_jobs=1
        ),
    }
    evaluation: dict[str, dict[str, object]] = {}
    for name, model in candidates.items():
        model.fit(Xs_train, y_train)
        evaluation[name] = _metrics(y_test, model.predict_proba(Xs_test)[:, 1])

    lr_auc = float(evaluation["logistic_regression"]["roc_auc"])  # type: ignore[arg-type]
    rf_auc = float(evaluation["random_forest"]["roc_auc"])  # type: ignore[arg-type]
    selected = "random_forest" if rf_auc > lr_auc + SIMPLICITY_MARGIN else "logistic_regression"
    model = candidates[selected]

    target = out_dir / version
    target.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, target / "model.pkl")
    joblib.dump(scaler, target / "scaler.pkl")
    feature_config = {
        "features": list(MODEL_FEATURES),
        "optional_unused_features": ["loan_to_value_ratio"],
        "training_means": dict(zip(MODEL_FEATURES, X_train.mean(axis=0).round(6).tolist(), strict=True)),
        "training_min": dict(zip(MODEL_FEATURES, X_train.min(axis=0).round(6).tolist(), strict=True)),
        "training_max": dict(zip(MODEL_FEATURES, X_train.max(axis=0).round(6).tolist(), strict=True)),
    }
    (target / "feature_config.json").write_text(json.dumps(feature_config, indent=2))
    dataset: dict[str, object] = {
        "type": data.kind,
        "description": data.description,
        "samples": len(data),
        "positive_rate": round(float(y.mean()), 4),
        "label_rule": data.label_rule,
    }
    if data.kind == "SYNTHETIC":
        dataset["seed"] = data.seed
    else:
        dataset.update(provenance=data.provenance, source=data.source, sha256=data.sha256)
    metadata = {
        "model_version": version,
        "selected_model": selected,
        "selection_rule": f"roc_auc; random_forest only if it beats logistic_regression by > {SIMPLICITY_MARGIN}",
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": dataset,
        "split": {"test_size": 0.2, "stratified": True, "train": len(y_train), "test": len(y_test)},
        "evaluation": evaluation,
        "thresholds": {"high": 0.7, "medium": 0.4},
        "versions": {"python": platform.python_version(), "scikit_learn": sklearn.__version__},
    }
    (target / "model_metadata.json").write_text(json.dumps(metadata, indent=2))
    (out_dir / "LATEST").write_text(version + "\n")
    return metadata


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Train the LoanOptima refinancing model.")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[3] / "ml" / "models")
    parser.add_argument("--samples", type=int, default=6000, help="synthetic examples to generate")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--version", default="refinance-v1")
    parser.add_argument("--dataset-csv", type=Path, default=None, help="also write the synthetic dataset here")
    parser.add_argument("--data", type=Path, default=None, help="CSV of REAL recorded outcomes (see export_outcomes)")
    parser.add_argument("--provenance", default="", help="required with --data: source and labelling of the data")
    parser.add_argument("--min-samples", type=int, default=MIN_REAL_SAMPLES)
    parser.add_argument("--min-per-class", type=int, default=MIN_PER_CLASS)
    args = parser.parse_args(argv)

    data = None
    if args.data is not None:
        try:
            data = load_real_csv(
                args.data, provenance=args.provenance, min_samples=args.min_samples, min_per_class=args.min_per_class
            )
        except DatasetError as exc:
            parser.error(f"cannot train on {args.data}: {exc}")
    meta = train(args.out, args.samples, args.seed, args.version, args.dataset_csv, data)
    print(
        json.dumps(
            {"selected": meta["selected_model"], "dataset": meta["dataset"], "evaluation": meta["evaluation"]},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
