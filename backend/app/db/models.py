"""SQLAlchemy models. PostgreSQL is the single source of truth.

Rules: UUID primary keys, foreign keys with indexes, NOT NULL by default,
CHECK constraints on financial invariants, audit timestamps. Derived values
(EMI, totals, schedules) are cached here but the engine stays authoritative.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base

Money = Numeric(18, 2)
Rate = Numeric(7, 4)

SCENARIO_TYPES = (
    "baseline",
    "monthly_prepayment",
    "annual_prepayment",
    "one_time_prepayment",
    "emi_increase",
    "tenure_reduction",
    "rate_change",
    "refinancing",
)
LOAN_TYPES = ("fixed_rate", "home", "personal", "vehicle", "education", "other")
EMI_FREQUENCIES = ("monthly", "quarterly", "half_yearly", "yearly")
RATE_TYPES = ("fixed", "floating")
RESET_POLICIES = ("keep_emi", "keep_tenure")
REPAYMENT_TYPES = ("amortizing", "step_up", "interest_only")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    loans: Mapped[list[Loan]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Loan(TimestampMixin, Base):
    __tablename__ = "loans"
    __table_args__ = (
        CheckConstraint("principal > 0", name="ck_loans_principal_positive"),
        CheckConstraint("outstanding_principal > 0", name="ck_loans_outstanding_positive"),
        CheckConstraint("outstanding_principal <= principal", name="ck_loans_outstanding_le_principal"),
        CheckConstraint("annual_interest_rate >= 0 AND annual_interest_rate <= 100", name="ck_loans_rate_range"),
        CheckConstraint("tenure_months > 0 AND tenure_months <= 1200", name="ck_loans_tenure_range"),
        CheckConstraint("remaining_months > 0 AND remaining_months <= tenure_months", name="ck_loans_remaining_range"),
        CheckConstraint("emi IS NULL OR emi > 0", name="ck_loans_emi_positive"),
        CheckConstraint(
            "prepayment_penalty_percent >= 0 AND prepayment_penalty_percent <= 100",
            name="ck_loans_penalty_range",
        ),
        CheckConstraint(_in("emi_frequency", EMI_FREQUENCIES), name="ck_loans_emi_frequency"),
        CheckConstraint(_in("rate_type", RATE_TYPES), name="ck_loans_rate_type"),
        CheckConstraint(_in("reset_policy", RESET_POLICIES), name="ck_loans_reset_policy"),
        CheckConstraint(_in("repayment_type", REPAYMENT_TYPES), name="ck_loans_repayment_type"),
        CheckConstraint("step_up_percent >= 0 AND step_up_percent <= 50", name="ck_loans_step_up_range"),
        CheckConstraint(
            "interest_only_months >= 0 AND interest_only_months < tenure_months", name="ck_loans_interest_only_range"
        ),
        CheckConstraint(_in("loan_type", LOAN_TYPES), name="ck_loans_loan_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    principal: Mapped[Decimal] = mapped_column(Money, nullable=False)
    outstanding_principal: Mapped[Decimal] = mapped_column(Money, nullable=False)
    annual_interest_rate: Mapped[Decimal] = mapped_column(Rate, nullable=False)
    tenure_months: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_months: Mapped[int] = mapped_column(Integer, nullable=False)
    emi: Mapped[Decimal | None] = mapped_column(Money, nullable=True)  # contractual EMI if known
    emi_frequency: Mapped[str] = mapped_column(String(16), nullable=False, default="monthly")
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    loan_type: Mapped[str] = mapped_column(String(32), nullable=False, default="fixed_rate")
    prepayment_penalty_percent: Mapped[Decimal] = mapped_column(Rate, nullable=False, default=Decimal(0))
    property_value: Mapped[Decimal | None] = mapped_column(Money, nullable=True)  # for loan-to-value
    # Floating rate: dated resets [{"effective_date": "YYYY-MM-DD", "annual_interest_rate": "9.25"}].
    rate_type: Mapped[str] = mapped_column(String(16), nullable=False, default="fixed", server_default="fixed")
    rate_resets: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    reset_policy: Mapped[str] = mapped_column(String(16), nullable=False, default="keep_emi", server_default="keep_emi")
    repayment_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="amortizing", server_default="amortizing"
    )
    step_up_percent: Mapped[Decimal] = mapped_column(Rate, nullable=False, default=Decimal(0), server_default="0")
    interest_only_months: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    user: Mapped[User] = relationship(back_populates="loans")
    scenarios: Mapped[list[Scenario]] = relationship(
        back_populates="loan", cascade="all, delete-orphan", passive_deletes=True
    )


class Scenario(Base):
    __tablename__ = "scenarios"
    __table_args__ = (CheckConstraint(_in("scenario_type", SCENARIO_TYPES), name="ck_scenarios_type"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    loan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("loans.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    scenario_type: Mapped[str] = mapped_column(String(32), nullable=False)
    parameters_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    loan: Mapped[Loan] = relationship(back_populates="scenarios")
    calculations: Mapped[list[Calculation]] = relationship(
        back_populates="scenario",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Calculation.created_at",
    )


class Calculation(Base):
    __tablename__ = "calculations"
    __table_args__ = (
        CheckConstraint("total_interest >= 0", name="ck_calculations_interest_nonneg"),
        CheckConstraint("total_principal >= 0", name="ck_calculations_principal_nonneg"),
        CheckConstraint("months_to_completion > 0", name="ck_calculations_months_positive"),
        Index("ix_calculations_scenario_hash", "scenario_id", "input_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    scenario_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("scenarios.id", ondelete="CASCADE"), index=True, nullable=False
    )
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    engine_version: Mapped[str] = mapped_column(String(16), nullable=False)
    emi: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total_interest: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total_principal: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total_payment: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total_cash_outflow: Mapped[Decimal] = mapped_column(Money, nullable=False)
    months_to_completion: Mapped[int] = mapped_column(Integer, nullable=False)
    interest_saved: Mapped[Decimal] = mapped_column(Money, nullable=False, default=Decimal(0))
    tenure_saved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    scenario: Mapped[Scenario] = relationship(back_populates="calculations")
    entries: Mapped[list[AmortizationEntry]] = relationship(
        back_populates="calculation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AmortizationEntry.period",
    )


class AmortizationEntry(Base):
    __tablename__ = "amortization_entries"
    __table_args__ = (
        UniqueConstraint("calculation_id", "period", name="uq_amortization_calc_period"),
        CheckConstraint("period > 0", name="ck_amort_period_positive"),
        CheckConstraint("opening_balance >= 0", name="ck_amort_opening_nonneg"),
        CheckConstraint("closing_balance >= 0", name="ck_amort_closing_nonneg"),
        CheckConstraint("interest_component >= 0", name="ck_amort_interest_nonneg"),
        CheckConstraint("principal_component >= 0", name="ck_amort_principal_nonneg"),
        CheckConstraint("prepayment >= 0", name="ck_amort_prepayment_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    calculation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("calculations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    period: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    opening_balance: Mapped[Decimal] = mapped_column(Money, nullable=False)
    emi: Mapped[Decimal] = mapped_column(Money, nullable=False)
    interest_component: Mapped[Decimal] = mapped_column(Money, nullable=False)
    principal_component: Mapped[Decimal] = mapped_column(Money, nullable=False)
    prepayment: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total_payment: Mapped[Decimal] = mapped_column(Money, nullable=False)
    closing_balance: Mapped[Decimal] = mapped_column(Money, nullable=False)
    cumulative_interest: Mapped[Decimal] = mapped_column(Money, nullable=False)
    cumulative_principal: Mapped[Decimal] = mapped_column(Money, nullable=False)

    calculation: Mapped[Calculation] = relationship(back_populates="entries")


class RefinancingPrediction(Base):
    __tablename__ = "refinancing_predictions"
    __table_args__ = (
        CheckConstraint(
            "opportunity_score IS NULL OR (opportunity_score >= 0 AND opportunity_score <= 1)",
            name="ck_refi_score_range",
        ),
        CheckConstraint("current_rate >= 0 AND market_rate >= 0", name="ck_refi_rates_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    loan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("loans.id", ondelete="CASCADE"), index=True, nullable=False
    )
    current_rate: Mapped[Decimal] = mapped_column(Rate, nullable=False)
    market_rate: Mapped[Decimal] = mapped_column(Rate, nullable=False)
    opportunity_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 5), nullable=True)
    opportunity_level: Mapped[str] = mapped_column(String(16), nullable=False)
    estimated_savings: Mapped[Decimal] = mapped_column(Money, nullable=False)
    net_savings: Mapped[Decimal] = mapped_column(Money, nullable=False)
    deterministic_worthwhile: Mapped[bool] = mapped_column(Boolean, nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Model inputs at analysis time, so a later real outcome can become a training example.
    features_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    outcome: Mapped[RefinancingOutcome | None] = relationship(
        back_populates="prediction", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )


class RefinancingOutcome(TimestampMixin, Base):
    """What actually happened after a refinancing analysis, as reported by the borrower.

    Only refinanced loans with a realized net saving produce a training label
    (the counterfactual for loans that were not refinanced is unknown).
    """

    __tablename__ = "refinancing_outcomes"
    __table_args__ = (
        CheckConstraint(
            "refinanced OR realized_net_savings IS NULL", name="ck_refi_outcome_savings_only_if_refinanced"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    prediction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("refinancing_predictions.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    refinanced: Mapped[bool] = mapped_column(Boolean, nullable=False)
    refinanced_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    realized_net_savings: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)

    prediction: Mapped[RefinancingPrediction] = relationship(back_populates="outcome")


class RefreshToken(Base):
    """One row per issued refresh token; only its SHA-256 is stored.

    Tokens rotate on every use. All tokens from one login share ``family_id``
    (the session): logging out, or presenting an already-used token (a sign
    of theft), revokes the whole family, and access tokens carry the family
    as ``sid`` so they stop working at once too.
    """

    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
