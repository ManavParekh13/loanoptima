# ml/

Refinancing opportunity model for LoanOptima.

> **The shipped model is trained on SYNTHETIC data.** No real borrower or lender
> data is used. Loans and market offers are sampled from documented ranges and
> labelled by the deterministic calculation engine. Once users record real
> refinancing outcomes, a model can be retrained on those; see
> [docs/ml.md](../docs/ml.md#retraining-on-real-outcomes).

| Folder | Contents |
|---|---|
| `data/` | Datasets, git-ignored: generated `synthetic_refinance.csv`, exported `real_outcomes.csv`. |
| `training/` | Entry point script for (re)training. |
| `models/` | Serialized, versioned release artifacts loaded by the API: `model.pkl`, `scaler.pkl`, `feature_config.json`, `model_metadata.json`. `LATEST` names the served version. |
| `evaluation/` | Evaluation reports per model version. |
| `notebooks/` | `refinance_model_walkthrough.ipynb`: data, evaluation, ROC, calibration, explanations, the real-data guardrails. Not needed to reproduce the model. |

## Retrain

```bash
# from the repo root (Linux / Docker recommended so artifacts match the runtime image)
make train
# or
cd backend && python -m app.ml.train --out ../ml/models --samples 6000 --seed 42 \
    --dataset-csv ../ml/data/synthetic_refinance.csv
```

Training is seeded, so the same command reproduces the same dataset, split and
model coefficients.

## Retrain on real outcomes

```bash
cd backend
python -m app.ml.export_outcomes --out ../ml/data/real_outcomes.csv
python -m app.ml.train --data ../ml/data/real_outcomes.csv     --provenance "LoanOptima users' reported refinancing results, <period>" --version refinance-v2
```
