"""Prepayment plans.

A plan answers one question: how much extra principal is *planned* for a
given period. The amortization loop caps the planned amount at the balance
that remains after the regular installment.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Protocol

from app.engine.errors import EngineValidationError
from app.engine.money import ZERO


class PrepaymentPlan(Protocol):
    def amount_for(self, period: int, payment_date: date | None) -> Decimal: ...

    @property
    def recurring_monthly_amount(self) -> Decimal: ...

    @property
    def largest_lump_sum(self) -> Decimal: ...


def _require_positive(amount: Decimal, name: str) -> None:
    if amount <= ZERO:
        raise EngineValidationError("INVALID_PREPAYMENT", f"{name} must be greater than zero", "amount")


def _require_period(period: int, name: str) -> None:
    if period < 1:
        raise EngineValidationError("INVALID_PREPAYMENT", f"{name} must be at least 1", name)


@dataclass(frozen=True)
class MonthlyPrepayment:
    amount: Decimal
    start_period: int = 1
    end_period: int | None = None

    def __post_init__(self) -> None:
        _require_positive(self.amount, "Monthly prepayment amount")
        _require_period(self.start_period, "start_period")
        if self.end_period is not None and self.end_period < self.start_period:
            raise EngineValidationError(
                "INVALID_PREPAYMENT", "end_period must not precede start_period", "end_period"
            )

    def amount_for(self, period: int, payment_date: date | None) -> Decimal:
        if period < self.start_period:
            return ZERO
        if self.end_period is not None and period > self.end_period:
            return ZERO
        return self.amount

    @property
    def recurring_monthly_amount(self) -> Decimal:
        return self.amount

    @property
    def largest_lump_sum(self) -> Decimal:
        return ZERO


@dataclass(frozen=True)
class AnnualPrepayment:
    """A lump sum once a year.

    With ``month`` (1-12) and a dated schedule, it is paid in the installment
    that falls in that calendar month (e.g. every March). Otherwise it is paid
    every 12th period starting at ``start_period``.
    """

    amount: Decimal
    month: int | None = None
    start_period: int = 12

    def __post_init__(self) -> None:
        _require_positive(self.amount, "Annual prepayment amount")
        _require_period(self.start_period, "start_period")
        if self.month is not None and not 1 <= self.month <= 12:
            raise EngineValidationError("INVALID_PREPAYMENT", "month must be between 1 and 12", "month")

    def amount_for(self, period: int, payment_date: date | None) -> Decimal:
        if self.month is not None and payment_date is not None:
            return self.amount if payment_date.month == self.month else ZERO
        if period >= self.start_period and (period - self.start_period) % 12 == 0:
            return self.amount
        return ZERO

    @property
    def recurring_monthly_amount(self) -> Decimal:
        return ZERO

    @property
    def largest_lump_sum(self) -> Decimal:
        return self.amount


@dataclass(frozen=True)
class OneTimePrepayment:
    amount: Decimal
    period: int

    def __post_init__(self) -> None:
        _require_positive(self.amount, "One-time prepayment amount")
        _require_period(self.period, "period")

    def amount_for(self, period: int, payment_date: date | None) -> Decimal:
        return self.amount if period == self.period else ZERO

    @property
    def recurring_monthly_amount(self) -> Decimal:
        return ZERO

    @property
    def largest_lump_sum(self) -> Decimal:
        return self.amount


@dataclass(frozen=True)
class CompositePrepayment:
    plans: tuple[PrepaymentPlan, ...] = field(default_factory=tuple)

    @classmethod
    def of(cls, plans: Iterable[PrepaymentPlan]) -> CompositePrepayment:
        return cls(tuple(plans))

    def amount_for(self, period: int, payment_date: date | None) -> Decimal:
        total = ZERO
        for plan in self.plans:
            total += plan.amount_for(period, payment_date)
        return total

    @property
    def recurring_monthly_amount(self) -> Decimal:
        return sum((p.recurring_monthly_amount for p in self.plans), ZERO)

    @property
    def largest_lump_sum(self) -> Decimal:
        return max((p.largest_lump_sum for p in self.plans), default=ZERO)
