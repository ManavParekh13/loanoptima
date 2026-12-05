#!/bin/sh
# Retrain the refinancing model on SYNTHETIC data and refresh the evaluation report.
set -e
cd "$(dirname "$0")/../../backend"
python -m app.ml.train --out ../ml/models --samples "${SAMPLES:-6000}" --seed "${SEED:-42}" \
  --dataset-csv ../ml/data/synthetic_refinance.csv
python - <<'PY'
import json, pathlib
models = pathlib.Path("../ml/models")
version = (models / "LATEST").read_text().strip()
meta = json.loads((models / version / "model_metadata.json").read_text())
out = pathlib.Path("../ml/evaluation") / f"{version}.json"
out.write_text(json.dumps({k: meta[k] for k in ("model_version", "selected_model", "selection_rule", "dataset", "split", "evaluation")}, indent=2))
print(f"wrote {out}")
PY
