from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ForbiddenError, NotFoundError
from app.db.models import Loan, User
from app.engine.amortization import LoanTerms, generate_schedule
from app.engine.errors import EngineValidationError
from app.engine.money import to_money
from app.schemas.loan import LoanCreate, LoanOut, LoanSummary, LoanUpdate, validate_loan_consistency
from app.utils.dates import add_months


def next_payment_date(loan: Loan) -> date:
    """First EMI falls one month after start_date; skip the installments already paid."""
    paid = loan.tenure_months - loan.remaining_months
    return add_months(loan.start_date, paid + 1)


def loan_terms(loan: Loan) -> LoanTerms:
    """The immutable baseline every calculation and scenario branches from."""
    return LoanTerms(
        principal=loan.outstanding_principal,
        annual_rate=loan.annual_interest_rate,
        months=loan.remaining_months,
        first_payment_date=next_payment_date(loan),
        emi=loan.emi,
    )


def summarize(loan: Loan) -> LoanSummary:
    schedule = generate_schedule(loan_terms(loan))
    return LoanSummary(
        emi=to_money(schedule.initial_emi),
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


def create_loan(db: Session, user: User, data: LoanCreate) -> Loan:
    loan = Loan(user_id=user.id, **data.model_dump())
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
    ):
        if required in changes and changes[required] is None:
            raise AppError(f"{required} cannot be null", code="INVALID_LOAN_PARAMETER", field=required)
    for key, value in changes.items():
        setattr(loan, key, value)
    try:
        validate_loan_consistency(loan.principal, loan.outstanding_principal, loan.tenure_months, loan.remaining_months)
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
