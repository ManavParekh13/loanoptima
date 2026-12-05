from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.schemas.common import Money, Rate

LoanType = Literal["fixed_rate", "home", "personal", "vehicle", "education", "other"]
EmiFrequency = Literal["monthly"]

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

    @model_validator(mode="after")
    def _consistent(self) -> LoanCreate:
        if self.outstanding_principal is None:
            self.outstanding_principal = self.principal
        if self.remaining_months is None:
            self.remaining_months = self.tenure_months
        validate_loan_consistency(self.principal, self.outstanding_principal, self.tenure_months, self.remaining_months)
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


class LoanSummary(BaseModel):
    emi: Money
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
    created_at: datetime
    updated_at: datetime
    summary: LoanSummary | None = None


class LoanList(BaseModel):
    items: list[LoanOut]
    total: int
    limit: int
    offset: int
