"""refinancing outcomes and feature snapshots (real-data retraining path)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06 06:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("refinancing_predictions", sa.Column("features_json", sa.JSON(), nullable=True))
    op.create_table(
        "refinancing_outcomes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("prediction_id", sa.Uuid(), nullable=False),
        sa.Column("refinanced", sa.Boolean(), nullable=False),
        sa.Column("refinanced_on", sa.Date(), nullable=True),
        sa.Column("realized_net_savings", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "refinanced OR realized_net_savings IS NULL", name="ck_refi_outcome_savings_only_if_refinanced"
        ),
        sa.ForeignKeyConstraint(["prediction_id"], ["refinancing_predictions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("prediction_id"),
    )


def downgrade() -> None:
    op.drop_table("refinancing_outcomes")
    op.drop_column("refinancing_predictions", "features_json")
