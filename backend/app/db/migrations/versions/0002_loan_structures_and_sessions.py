"""loan structures (frequency, floating rate, step-up, interest-only) and refresh-token sessions

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06 05:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("loans", sa.Column("rate_type", sa.String(length=16), server_default="fixed", nullable=False))
    op.add_column("loans", sa.Column("rate_resets", sa.JSON(), server_default="[]", nullable=False))
    op.add_column("loans", sa.Column("reset_policy", sa.String(length=16), server_default="keep_emi", nullable=False))
    op.add_column(
        "loans", sa.Column("repayment_type", sa.String(length=16), server_default="amortizing", nullable=False)
    )
    op.add_column(
        "loans", sa.Column("step_up_percent", sa.Numeric(precision=7, scale=4), server_default="0", nullable=False)
    )
    op.add_column("loans", sa.Column("interest_only_months", sa.Integer(), server_default="0", nullable=False))

    op.drop_constraint("ck_loans_emi_frequency", "loans", type_="check")
    op.create_check_constraint(
        "ck_loans_emi_frequency", "loans", "emi_frequency IN ('monthly', 'quarterly', 'half_yearly', 'yearly')"
    )
    op.create_check_constraint("ck_loans_rate_type", "loans", "rate_type IN ('fixed', 'floating')")
    op.create_check_constraint("ck_loans_reset_policy", "loans", "reset_policy IN ('keep_emi', 'keep_tenure')")
    op.create_check_constraint(
        "ck_loans_repayment_type", "loans", "repayment_type IN ('amortizing', 'step_up', 'interest_only')"
    )
    op.create_check_constraint("ck_loans_step_up_range", "loans", "step_up_percent >= 0 AND step_up_percent <= 50")
    op.create_check_constraint(
        "ck_loans_interest_only_range", "loans", "interest_only_months >= 0 AND interest_only_months < tenure_months"
    )

    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(op.f("ix_refresh_tokens_family_id"), "refresh_tokens", ["family_id"], unique=False)
    op.create_index(op.f("ix_refresh_tokens_user_id"), "refresh_tokens", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_refresh_tokens_user_id"), table_name="refresh_tokens")
    op.drop_index(op.f("ix_refresh_tokens_family_id"), table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    for name in (
        "ck_loans_interest_only_range",
        "ck_loans_step_up_range",
        "ck_loans_repayment_type",
        "ck_loans_reset_policy",
        "ck_loans_rate_type",
        "ck_loans_emi_frequency",
    ):
        op.drop_constraint(name, "loans", type_="check")
    op.execute("UPDATE loans SET emi_frequency = 'monthly' WHERE emi_frequency <> 'monthly'")
    op.create_check_constraint("ck_loans_emi_frequency", "loans", "emi_frequency IN ('monthly')")
    for column in (
        "interest_only_months",
        "step_up_percent",
        "repayment_type",
        "reset_policy",
        "rate_resets",
        "rate_type",
    ):
        op.drop_column("loans", column)
