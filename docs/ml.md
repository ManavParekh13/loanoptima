# Refinancing opportunity model

> **Training data is SYNTHETIC.** LoanOptima has no real borrower, lender or
> outcome data. Nothing here should be read as evidence about real-world
> refinancing behaviour. Every artifact and API response that uses the model
> says so (`dataset.type = "SYNTHETIC"`, `ml.training_data = "SYNTHETIC"`).

## Role: ranking, not deciding

The model gives an **opportunity score** (0–1) that ranks how promising
refinancing looks, along with feature-level drivers. The **decision**
(`worthwhile`) comes only from the deterministic engine's net savings
(`app/engine/refinance.py`). When the two disagree, the response says so and
the deterministic result takes precedence.

## Features

| Feature | Source |
|---|---|
| `current_interest_rate` | loan |
| `market_interest_rate` | request |
| `rate_difference` | current − market |
| `outstanding_principal` | loan |
| `remaining_months` | loan |
| `current_emi` | engine |
| `new_emi` | engine (new loan terms) |
| `estimated_refinance_cost` | engine (processing fee + fixed fees + foreclosure penalty) |
| `estimated_interest_saving` | engine (gross interest difference) |

`loan_to_value_ratio` is computed when a property value is known but is **not**
a model input. The spec says to add features only when reliable data exists,
and there is no data to learn it from. Validation rejects missing, non-finite
or negative values (`app/ml/features.py`).

## Synthetic dataset and label

`app/ml/datasets.py::generate_synthetic` samples, with a fixed seed:

| Variable | Range |
|---|---|
| outstanding principal | log-uniform ≈ ₹1L – ₹2Cr |
| current rate | 6.5 – 14% |
| market rate | current + N(−0.9, 1.1), clipped to 5.5 – 16% |
| remaining months | 6 – 300 |
| processing fee | 0 – 1.5% |
| fixed fees | ₹0 – 30,000 |
| foreclosure penalty | mostly 0, sometimes 1–3% |

Label: `refinance_worthwhile = 1` if the deterministic net saving is at least
`max(₹25,000, 1% of outstanding)`, meaning a *meaningful* saving, not just a
positive one (`app/ml/labels.py`).

Because labels come from the engine, the model is a fast, explainable
surrogate of the engine's verdict. High metrics measure how well it learns
that rule, not real-world predictive power. Real labels (for example, whether
borrowers who refinanced were better off) would be needed before claiming
more.

## Pipeline

```
generate (seeded) → validate (drop invalid draws) → features → stratified 80/20 split
→ StandardScaler → LogisticRegression + RandomForest → evaluate → select → serialize
```

Selection rule: prefer logistic regression, and choose the random forest only
if its ROC-AUC beats LR's by more than 0.01 (the spec says to avoid complex
models unless they prove better).

### Current model (`refinance-v1`)

6,000 samples, seed 42, positive rate 45%, test set 1,200.

| Model | Accuracy | Precision | Recall | F1 | ROC-AUC |
|---|---|---|---|---|---|
| **Logistic regression (selected)** | 0.9425 | 0.9486 | 0.9222 | 0.9352 | 0.9904 |
| Random forest | 0.9858 | 0.9798 | 0.9889 | 0.9843 | 0.9989 |

The random forest's ROC-AUC lead (0.0085) is under the 0.01 margin, so the
simpler model ships. Confusion matrices are in
`ml/models/refinance-v1/model_metadata.json` and `ml/evaluation/refinance-v1.json`.

## Artifacts and versioning

```
ml/models/LATEST                          → refinance-v1
ml/models/refinance-v1/model.pkl          (joblib)
ml/models/refinance-v1/scaler.pkl
ml/models/refinance-v1/feature_config.json  (feature order, training mean/min/max)
ml/models/refinance-v1/model_metadata.json  (version, dataset, metrics, versions)
```

`ModelRegistry` loads a version once and caches it. Missing or corrupt
artifacts raise `ModelUnavailableError`, and the API falls back to
deterministic-only analysis (`ml.available = false`). `/api/v1/ready` reports
the model status. Every prediction stored in `refinancing_predictions` records
`model_version`.

Pickle files run code when loaded. They are produced only by this repository's
training script and must never be loaded from untrusted sources.

## Inference and explanations

* Score = `predict_proba`, clipped to [0, 1]. Levels: HIGH ≥ 0.7, MEDIUM ≥ 0.4, otherwise LOW.
* Confidence is "high", "medium" or "low", based on distance from 0.5. It drops
  to "low" when any feature is outside the training range.
* Drivers are model-agnostic: each feature in turn is replaced with its
  training mean, and the change in score is that feature's impact. The top 4
  come back with readable labels such as `+1.60% rate gap`,
  `₹38.4L balance`, `84 months remaining` and `-₹34K refinancing cost`.

## Retraining

```bash
make train          # runs ml/training/train_refinance.sh in the Linux test image
```

The image is used so the pickled artifacts match the runtime's scikit-learn
version. Training is seeded and reproducible.

### Retraining on real outcomes

Real data has to come from users. Nothing in the repository fabricates it.
The path from a user's report to a served model works like this:

1. **Capture.** Every refinancing analysis stores its model inputs
   (`refinancing_predictions.features_json`).
2. **Report.** Months later the borrower records what happened:
   - API: `PUT /api/v1/refinancing-analyses/{id}/outcome` with
     `{refinanced, realized_net_savings, refinanced_on, notes}`;
   - UI: the "Past analyses" section of the Refinancing page.
3. **Label.**
   - A refinanced loan with a realized saving gets
     `label_rule(realized_net_savings, outstanding)`. That is the same
     definition as the synthetic label, now applied to what actually happened.
   - A loan that was not refinanced is kept but excluded from training, since
     its counterfactual is unknown.
4. **Export.** `python -m app.ml.export_outcomes --out ../ml/data/real_outcomes.csv`
   writes one row per labelled outcome: the numeric features, the realized
   saving and the label. No user, loan or analysis identifiers are written.
5. **Train.**
   `python -m app.ml.train --data ../ml/data/real_outcomes.csv --provenance "<source, period, labelling>" --version refinance-v2`.
   `app/ml/datasets.py::load_real_csv` refuses the data when:
   - no provenance statement is given;
   - the file is marked `SYNTHETIC`;
   - columns are missing, or values are non-numeric, non-finite or out of
     range (the error names the line);
   - there are fewer than 200 rows, or fewer than 20 of either class.
6. **Record.** `model_metadata.json` records `dataset.type = "REAL"`,
   `samples`, `provenance`, `source` and the file's `sha256`. The API's ML note
   is built from that metadata, so the product keeps saying "SYNTHETIC" until
   a model really was trained on real outcomes.
7. **Ship.** Compare the new version's held-out metrics with the current one,
   then point `ml/models/LATEST` at it.

### Notebook

`ml/notebooks/refinance_model_walkthrough.ipynb` (executed, outputs saved)
covers:

- the training data and how the label rule separates it;
- held-out evaluation, reproducing the metadata's ROC-AUC of 0.9904;
- the ROC curve;
- calibration by decile: the model is overconfident in the upper middle, at
  0.82 predicted vs 0.93 observed;
- one explained prediction;
- the real-data guardrails in action.

## Quality gates (`backend/tests/unit/test_ml.py`)

Feature generation matches the engine. Missing, NaN, infinite and negative
inputs are rejected. All four artifacts load and the version matches `LATEST`.
Missing artifacts raise. The metadata records all five metrics and the
confusion matrix. Scores stay within [0, 1] over 150 random loans. A clearly
good offer outranks a poor one. Predictions are deterministic. Drivers are
present.
