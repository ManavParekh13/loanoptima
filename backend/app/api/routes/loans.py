from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.dependencies import DB, CurrentUser, OwnedLoan
from app.schemas.calculation import AmortizationOut, CalculationOut
from app.schemas.loan import LoanCreate, LoanList, LoanOut, LoanUpdate
from app.services import calculation_service as calc_svc
from app.services import loan_service

router = APIRouter(prefix="/loans", tags=["loans"])


@router.post("", response_model=LoanOut, status_code=status.HTTP_201_CREATED)
def create_loan(body: LoanCreate, user: CurrentUser, db: DB) -> LoanOut:
    return loan_service.to_out(loan_service.create_loan(db, user, body))


@router.get("", response_model=LoanList)
def list_loans(
    user: CurrentUser,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LoanList:
    loans, total = loan_service.list_loans(db, user, limit, offset)
    return LoanList(items=[loan_service.to_out(x) for x in loans], total=total, limit=limit, offset=offset)


@router.get("/{loan_id}", response_model=LoanOut)
def get_loan(loan: OwnedLoan) -> LoanOut:
    return loan_service.to_out(loan)


@router.put("/{loan_id}", response_model=LoanOut)
def update_loan(body: LoanUpdate, loan: OwnedLoan, db: DB) -> LoanOut:
    return loan_service.to_out(loan_service.update_loan(db, loan, body))


@router.delete("/{loan_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_loan(loan: OwnedLoan, db: DB) -> Response:
    loan_service.delete_loan(db, loan)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{loan_id}/calculate", response_model=CalculationOut)
def calculate(loan: OwnedLoan, db: DB) -> CalculationOut:
    result, calc, cached, scenario = calc_svc.calculate_baseline(db, loan)
    return CalculationOut(
        calculation_id=calc.id,
        scenario_id=scenario.id,
        loan_id=loan.id,
        engine_version=calc.engine_version,
        cached=cached,
        metrics=calc_svc.metrics_dict(result.metrics),
        next_payment_date=loan_service.next_payment_date(loan),
    )


@router.get("/{loan_id}/amortization", response_model=AmortizationOut)
def amortization(loan: OwnedLoan, db: DB) -> AmortizationOut:
    result, calc, _, _ = calc_svc.calculate_baseline(db, loan)
    return AmortizationOut(
        loan_id=loan.id,
        calculation_id=calc.id,
        metrics=calc_svc.metrics_dict(result.metrics),
        entries=calc_svc.schedule_rows(result.schedule),
    )
