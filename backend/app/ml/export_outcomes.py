"""Export recorded refinancing outcomes as a training CSV.

    python -m app.ml.export_outcomes --out ../ml/data/real_outcomes.csv

One row per analysis whose borrower reported refinancing and the net saving
they actually realized. Rows hold only the model's numeric inputs, the
realized saving and the label (``label_rule`` applied to the realized saving):
no user, loan or analysis identifiers leave the database.

Train on it with:

    python -m app.ml.train --data ../ml/data/real_outcomes.csv \
        --provenance "LoanOptima users' reported refinancing results, <date range>" --version refinance-v2
"""

from __future__ import annotations

import argparse
import csv
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import RefinancingOutcome, RefinancingPrediction
from app.ml.datasets import LABEL
from app.ml.features import MODEL_FEATURES
from app.ml.labels import label_rule


def labelled_rows(db: Session) -> list[list[object]]:
    rows: list[list[object]] = []
    query = (
        select(RefinancingPrediction, RefinancingOutcome)
        .join(RefinancingOutcome, RefinancingOutcome.prediction_id == RefinancingPrediction.id)
        .where(
            RefinancingOutcome.refinanced.is_(True),
            RefinancingOutcome.realized_net_savings.is_not(None),
            RefinancingPrediction.features_json.is_not(None),
        )
        .order_by(RefinancingPrediction.created_at, RefinancingPrediction.id)
    )
    for pred, outcome in db.execute(query).all():
        feats = pred.features_json or {}
        if any(f not in feats for f in MODEL_FEATURES):
            continue  # recorded by an older feature set
        realized = Decimal(outcome.realized_net_savings)
        label = label_rule(realized, Decimal(str(feats["outstanding_principal"])))
        rows.append([*(feats[f] for f in MODEL_FEATURES), float(realized), label])
    return rows


def export(db: Session, out: Path) -> int:
    rows = labelled_rows(db)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        fh.write(
            f"# REAL OUTCOMES exported {datetime.now(UTC).date().isoformat()}: borrower-reported refinancing "
            "results; label = realized net saving >= max(25000, 1% of outstanding)\n"
        )
        writer = csv.writer(fh)
        writer.writerow([*MODEL_FEATURES, "realized_net_savings", LABEL])
        writer.writerows(rows)
    return len(rows)


def main(argv: list[str] | None = None) -> None:
    from app.db.database import SessionLocal

    parser = argparse.ArgumentParser(description="Export recorded refinancing outcomes for training.")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    with SessionLocal() as db:
        n = export(db, args.out)
    print(f"wrote {n} labelled outcomes to {args.out}")


if __name__ == "__main__":
    main()
