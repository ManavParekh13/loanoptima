from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.schemas.common import Money, Rate

LoanType = Literal["fixed_rate", "home", "personal", "vehicle", "education", "other"]
EmiFrequency = Literal["monthly", "quarterly", "half_yearly", "yearly"]
RateType = Literal["fixed", "floating"]
ResetPolicy = Literal["keep_emi", "keep_tenure"]
RepaymentType = Literal["amortizing", "step_up", "interest_only"]
PERIOD_MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 12}
MAX_RATE_RESETS = 120

MAX_PRINCIPAL = Decimal("1000000000000")  # 1 lakh crore - guards against typos / overflow
MIN_START = date(1950, 1, 1)
MAX_START = date(2100, 12, 31)


def _bad(message: str) -> PydanticCustomError:
    return PydanticCustomError("INVALID_LOAN_PARAMETER", message)


def _check_principal(v: Decimal | None, label: str) -> Decimal | None:
    if v is None:
        return v
    if v <= 0:
        raise _bad(f"{label} must be greater than zero")
    if v > MAX_PRINCIPAL:
        raise _bad(f"{label} is unrealistically large")
    if v != v.quantize(Decimal("0.01")):
        raise _bad(f"{label} must have at most 2 decimal places")
    return v


def _check_rate(v: Decimal | None) -> Decimal | None:
    if v is None:
        return v
    if v < 0:
        raise _bad("Interest rate must be greater than or equal to zero")
    if v > 100:
        raise _bad("Interest rate must not exceed 100")
    return v


def _check_months(v: int | None, label: str) -> int | None:
    if v is None:
        return v
    if v < 1:
        raise _bad(f"{label} must be at least 1 month")
    if v > 1200:
        raise _bad(f"{label} must not exceed 1200 months")
    return v


def _check_date(v: date | None) -> date | None:
    if v is not None and not (MIN_START <= v <= MAX_START):
        raise _bad("Start date must be between 1950-01-01 and 2100-12-31")
    return v


def _check_penalty(v: Decimal | None) -> Decimal | None:
    if v is not None and (v < 0 or v > 100):
        raise _bad("Prepayment penalty must be between 0 and 100 percent")
    return v


class RateReset(BaseModel):
    """A floating-rate reset: from ``effective_date`` the loan charges ``annual_interest_rate``."""

    effective_date: date
    annual_interest_rate: Decimal

    @field_validator("annual_interest_rate")
    @classmethod
    def _v_rate(cls, v):
        return _check_rate(v)

    @field_validator("effective_date")
    @classmethod
    def _v_date(cls, v):
        return _check_date(v)


class RateResetOut(BaseModel):
    effective_date: date
    annual_interest_rate: Rate


def validate_structure(
    *,
    tenure_months: int,
    remaining_months: int,
    emi_frequency: str,
    rate_type: str,
    rate_resets: list,
    repayment_type: str,
    step_up_percent: Decimal,
    interest_only_months: int,
) -> None:
    """Cross-field rules for frequency, floating rate and repayment structure."""
    pm = PERIOD_MONTHS[emi_frequency]
    if tenure_months % pm or remaining_months % pm:
        raise _bad(f"Tenure and remaining tenure must be whole {emi_frequency.replace('_', '-')} installments")
    if rate_type == "fixed" and rate_resets:
        raise _bad("Rate resets apply only to floating-rate loans")
    dates = [r["effective_date"] if isinstance(r, dict) else r.effective_date for r in rate_resets]
    if len(set(dates)) != len(dates):
        raise _bad("Two rate resets share an effective date")
    if len(dates) > MAX_RATE_RESETS:
        raise _bad(f"At most {MAX_RATE_RESETS} rate resets")
    if repayment_type == "step_up":
        if not 0 < step_up_percent <= 50:
            raise _bad("Step-up loans need a yearly step-up between 0 and 50 percent")
    elif step_up_percent:
        raise _bad("Step-up percentage applies only to step-up loans")
    if repayment_type == "interest_only":
        if not 0 < interest_only_months < tenure_months:
            raise _bad("Interest-only loans need an interest-only period shorter than the tenure")
        if interest_only_months % pm:
            raise _bad("The interest-only period must be whole installments")
    elif interest_only_months:
        raise _bad("Interest-only months apply only to interest-only loans")


class _LoanFields(BaseModel):
    @field_validator("principal", check_fields=False)
    @classmethod
    def _v_principal(cls, v):
        return _check_principal(v, "Principal")

    @field_validator("outstanding_principal", check_fields=False)
    @classmethod
    def _v_outstanding(cls, v):
        return _check_principal(v, "Outstanding principal")

    @field_validator("emi", check_fields=False)
    @classmethod
    def _v_emi(cls, v):
        return _check_principal(v, "EMI")

    @field_validator("property_value", check_fields=False)
    @classmethod
    def _v_property(cls, v):
        return _check_principal(v, "Property value")

    @field_validator("annual_interest_rate", check_fields=False)
    @classmethod
    def _v_rate(cls, v):
        return _check_rate(v)

    @field_validator("tenure_months", check_fields=False)
    @classmethod
    def _v_tenure(cls, v):
        return _check_months(v, "Tenure")

    @field_validator("remaining_months", check_fields=False)
    @classmethod
    def _v_remaining(cls, v):
        return _check_months(v, "Remaining tenure")

    @field_validator("start_date", check_fields=False)
    @classmethod
    def _v_date(cls, v):
        return _check_date(v)

    @field_validator("prepayment_penalty_percent", check_fields=False)
    @classmethod
    def _v_penalty(cls, v):
        return _check_penalty(v)


class LoanCreate(_LoanFields):
    name: str = Field(min_length=1, max_length=120)
    principal: Decimal
    outstanding_principal: Decimal | None = None  # defaults to principal (new loan)
    annual_interest_rate: Decimal
    tenure_months: int
    remaining_months: int | None = None  # defaults to tenure_months
    emi: Decimal | None = None  # contractual EMI if known; otherwise computed
    emi_frequency: EmiFrequency = "monthly"
    start_date: date
    loan_type: LoanType = "fixed_rate"
    prepayment_penalty_percent: Decimal = Decimal(0)
    property_value: Decimal | None = None
    rate_type: RateType = "fixed"
    rate_resets: list[RateReset] = Field(default_factory=list)
    reset_policy: ResetPolicy = "keep_emi"
    repayment_type: RepaymentType = "amortizing"
    step_up_percent: Decimal = Decimal(0)
    interest_only_months: int = Field(default=0, ge=0, le=1199)

    @model_validator(mode="after")
    def _consistent(self) -> LoanCreate:
        if self.outstanding_principal is None:
            self.outstanding_principal = self.principal
        if self.remaining_months is None:
            self.remaining_months = self.tenure_months
        validate_loan_consistency(self.principal, self.outstanding_principal, self.tenure_months, self.remaining_months)
        validate_structure(
            tenure_months=self.tenure_months,
            remaining_months=self.remaining_months,
            emi_frequency=self.emi_frequency,
            rate_type=self.rate_type,
            rate_resets=self.rate_resets,
            repayment_type=self.repayment_type,
            step_up_percent=self.step_up_percent,
            interest_only_months=self.interest_only_months,
        )
        return self


def validate_loan_consistency(principal, outstanding, tenure, remaining) -> None:
    if outstanding > principal:
        raise _bad("Outstanding principal must not exceed the original principal")
    if remaining > tenure:
        raise _bad("Remaining tenure must not exceed the original tenure")


class LoanUpdate(_LoanFields):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    principal: Decimal | None = None
    outstanding_principal: Decimal | None = None
    annual_interest_rate: Decimal | None = None
    tenure_months: int | None = None
    remaining_months: int | None = None
    emi: Decimal | None = None
    emi_frequency: EmiFrequency | None = None
    start_date: date | None = None
    loan_type: LoanType | None = None
    prepayment_penalty_percent: Decimal | None = None
    property_value: Decimal | None = None
    rate_type: RateType | None = None
    rate_resets: list[RateReset] | None = None
    reset_policy: ResetPolicy | None = None
    repayment_type: RepaymentType | None = None
    step_up_percent: Decimal | None = None
    interest_only_months: int | None = Field(default=None, ge=0, le=1199)


class LoanSummary(BaseModel):
    emi: Money  # per installment; for interest-only loans, the EMI once the interest-only phase ends
    current_installment: Money  # what the next installment actually is
    installment_months: int
    remaining_interest: Money
    remaining_payment: Money
    months_to_completion: int
    next_payment_date: date
    completion_date: date | None


class LoanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    principal: Money
    outstanding_principal: Money
    annual_interest_rate: Rate
    tenure_months: int
    remaining_months: int
    emi: Money | None
    emi_frequency: str
    start_date: date
    loan_type: str
    prepayment_penalty_percent: Rate
    property_value: Money | None
    rate_type: str
    rate_resets: list[RateResetOut]
    reset_policy: str
    repayment_type: str
    step_up_percent: Rate
    interest_only_months: int
    created_at: datetime
    updated_at: datetime
    summary: LoanSummary | None = None


class LoanList(BaseModel):
    items: list[LoanOut]
    total: int
    limit: int
    offset: int
