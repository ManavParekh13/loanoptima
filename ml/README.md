# ml/

Refinancing opportunity model for LoanOptima.

> **All training data here is SYNTHETIC.** No real borrower or lender data is used.
> Loans and market offers are sampled from documented ranges and labelled by the
> deterministic calculation engine. See [docs/ml.md](../docs/ml.md).

| Folder | Contents |
|---|---|
| `data/` | Generated datasets (`synthetic_refinance.csv`, git-ignored; regenerate with the command below). |
| `training/` | Entry point script for (re)training. |
| `models/` | Serialized, versioned release artifacts loaded by the API: `model.pkl`, `scaler.pkl`, `feature_config.json`, `model_metadata.json`. `LATEST` names the served version. |
| `evaluation/` | Evaluation reports per model version. |
| `notebooks/` | Exploratory notebooks (none required to reproduce the model). |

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
