from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ForbiddenError, NotFoundError
from app.db.models import Loan, User
from app.engine.amortization import LoanTerms, RateChange, generate_schedule
from app.engine.emi import PERIOD_MONTHS
from app.engine.errors import EngineValidationError
from app.engine.money import D, to_money
from app.schemas.loan import (
    LoanCreate,
    LoanOut,
    LoanSummary,
    LoanUpdate,
    validate_loan_consistency,
    validate_structure,
)
from app.utils.dates import add_months, months_between


def period_months(loan: Loan) -> int:
    return PERIOD_MONTHS[loan.emi_frequency or "monthly"]


def next_payment_date(loan: Loan) -> date:
    """First installment falls one period after start_date; skip the ones already paid."""
    paid = loan.tenure_months - loan.remaining_months
    return add_months(loan.start_date, paid + period_months(loan))


def _reset_month(first_payment: date, effective: date, period_months: int) -> int:
    """Loan month (1-based) from which a reset dated ``effective`` applies.

    Month m falls on ``first_payment + (m - period_months)`` months: installments
    are paid in arrears, so a quarter's last month is its payment date. The reset
    applies from the first month on or after ``effective``, i.e. from the
    installment covering that month.
    """
    gap = months_between(first_payment, effective)
    if add_months(first_payment, gap) < effective:
        gap += 1
    return max(gap + period_months, 1)


def rate_resets(loan: Loan, first_payment: date) -> tuple[RateChange, ...]:
    """Dated floating-rate resets -> engine rate changes.

    Resets dated on or before the next due date are already in force: the latest
    of them sets the rate from month 1.
    """
    if loan.rate_type != "floating" or not loan.rate_resets:
        return ()
    by_month: dict[int, tuple[date, RateChange]] = {}
    for item in loan.rate_resets:
        effective = date.fromisoformat(str(item["effective_date"]))
        month = _reset_month(first_payment, effective, period_months(loan))
        if month > 1200:
            continue
        change = RateChange(month, D(item["annual_interest_rate"]), loan.reset_policy or "keep_emi")
        if month not in by_month or by_month[month][0] < effective:
            by_month[month] = (effective, change)
    return tuple(change for _, (_, change) in sorted(by_month.items()))


def loan_terms(loan: Loan) -> LoanTerms:
    """The immutable baseline every calculation and scenario branches from.

    For a loan in progress, contractual features are positioned relative to
    today: the interest-only months still left, and how far into its current
    step-up year the loan is.
    """
    first = next_payment_date(loan)
    elapsed = loan.tenure_months - loan.remaining_months
    repayment = loan.repayment_type or "amortizing"
    return LoanTerms(
        principal=loan.outstanding_principal,
        annual_rate=loan.annual_interest_rate,
        months=loan.remaining_months,
        first_payment_date=first,
        emi=loan.emi,
        period_months=period_months(loan),
        rate_resets=rate_resets(loan, first),
        interest_only_months=max((loan.interest_only_months or 0) - elapsed, 0) if repayment == "interest_only" else 0,
        step_up_percent=D(loan.step_up_percent or 0) if repayment == "step_up" else D(0),
        step_up_offset_months=elapsed % 12 if repayment == "step_up" else 0,
    )


def summarize(loan: Loan) -> LoanSummary:
    schedule = generate_schedule(loan_terms(loan))
    return LoanSummary(
        emi=to_money(schedule.initial_emi),
        current_installment=to_money(schedule.installments[0].emi),
        installment_months=schedule.period_months,
        remaining_interest=to_money(schedule.total_interest),
        remaining_payment=to_money(schedule.total_payment),
        months_to_completion=schedule.months,
        next_payment_date=next_payment_date(loan),
        completion_date=schedule.installments[-1].payment_date,
    )


def to_out(loan: Loan, with_summary: bool = True) -> LoanOut:
    out = LoanOut.model_validate(loan)
    if with_summary:
        out.summary = summarize(loan)
    return out


def _validate_with_engine(loan: Loan) -> None:
    """Reject terms the engine cannot amortize (e.g. an EMI below monthly interest)."""
    generate_schedule(loan_terms(loan))


def _json_resets(resets: list | None) -> list[dict[str, str]]:
    return [
        {"effective_date": r.effective_date.isoformat(), "annual_interest_rate": str(r.annual_interest_rate)}
        for r in sorted(resets or [], key=lambda r: r.effective_date)
    ]


def create_loan(db: Session, user: User, data: LoanCreate) -> Loan:
    fields = data.model_dump(exclude={"rate_resets"})
    loan = Loan(user_id=user.id, **fields, rate_resets=_json_resets(data.rate_resets))
    _validate_with_engine(loan)
    db.add(loan)
    db.commit()
    db.refresh(loan)
    return loan


def list_loans(db: Session, user: User, limit: int, offset: int) -> tuple[list[Loan], int]:
    total = db.scalar(select(func.count()).select_from(Loan).where(Loan.user_id == user.id)) or 0
    rows = db.scalars(
        select(Loan)
        .where(Loan.user_id == user.id)
        .order_by(Loan.created_at.desc(), Loan.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total


def get_owned_loan(db: Session, user: User, loan_id: uuid.UUID) -> Loan:
    loan = db.get(Loan, loan_id)
    if loan is None:
        raise NotFoundError("Loan not found", code="LOAN_NOT_FOUND")
    if loan.user_id != user.id:
        raise ForbiddenError("You do not have access to this loan", code="LOAN_FORBIDDEN")
    return loan


def update_loan(db: Session, loan: Loan, data: LoanUpdate) -> Loan:
    changes = data.model_dump(exclude_unset=True)
    for required in (
        "name",
        "principal",
        "outstanding_principal",
        "annual_interest_rate",
        "tenure_months",
        "remaining_months",
        "emi_frequency",
        "start_date",
        "loan_type",
        "prepayment_penalty_percent",
        "rate_type",
        "rate_resets",
        "reset_policy",
        "repayment_type",
        "step_up_percent",
        "interest_only_months",
    ):
        if required in changes and changes[required] is None:
            raise AppError(f"{required} cannot be null", code="INVALID_LOAN_PARAMETER", field=required)
    if "rate_resets" in changes:
        changes["rate_resets"] = _json_resets(data.rate_resets)
    for key, value in changes.items():
        setattr(loan, key, value)
    try:
        validate_loan_consistency(loan.principal, loan.outstanding_principal, loan.tenure_months, loan.remaining_months)
        validate_structure(
            tenure_months=loan.tenure_months,
            remaining_months=loan.remaining_months,
            emi_frequency=loan.emi_frequency,
            rate_type=loan.rate_type,
            rate_resets=loan.rate_resets,
            repayment_type=loan.repayment_type,
            step_up_percent=D(loan.step_up_percent),
            interest_only_months=loan.interest_only_months,
        )
        _validate_with_engine(loan)
    except EngineValidationError:
        db.rollback()
        raise
    except ValueError as exc:  # PydanticCustomError from the consistency check
        db.rollback()
        raise AppError(str(exc), code="INVALID_LOAN_PARAMETER") from exc
    db.commit()
    db.refresh(loan)
    return loan


def delete_loan(db: Session, loan: Loan) -> None:
    db.delete(loan)
    db.commit()
