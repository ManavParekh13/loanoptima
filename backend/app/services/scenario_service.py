from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, NotFoundError
from app.db.models import Loan, Scenario, User
from app.engine.scenario import ScenarioResult, build_levers, run_scenario
from app.schemas.scenario import ScenarioCreate, ScenarioOut
from app.services import calculation_service as calc_svc
from app.services.loan_service import loan_terms


def to_out(scenario: Scenario, result: ScenarioResult, include_schedule: bool = False) -> ScenarioOut:
    return ScenarioOut(
        id=scenario.id,
        loan_id=scenario.loan_id,
        name=scenario.name,
        scenario_type=scenario.scenario_type,
        parameters=scenario.parameters_json or {},
        created_at=scenario.created_at,
        metrics=calc_svc.metrics_dict(result.metrics),
        comparison=calc_svc.comparison_dict(result.comparison),
        schedule=calc_svc.schedule_rows(result.schedule) if include_schedule else None,
    )


def create(db: Session, loan: Loan, data: ScenarioCreate) -> tuple[Scenario, ScenarioResult]:
    # Validate first: the engine rejects bad parameters before anything is written.
    build_levers(loan_terms(loan), data.scenario_type, data.parameters)
    scenario = Scenario(
        loan_id=loan.id,
        name=data.name or data.scenario_type.replace("_", " ").title(),
        scenario_type=data.scenario_type,
        parameters_json=data.parameters,
    )
    db.add(scenario)
    db.flush()
    result, _, _ = calc_svc.evaluate(db, loan, scenario)
    db.refresh(scenario)
    return scenario, result


def list_for_loan(db: Session, loan: Loan) -> tuple[list[tuple[Scenario, ScenarioResult]], ScenarioResult]:
    scenarios = db.scalars(
        select(Scenario).where(Scenario.loan_id == loan.id).order_by(Scenario.created_at, Scenario.id)
    ).all()
    baseline = run_scenario(loan_terms(loan), "baseline")
    out = []
    for s in scenarios:
        result, _, _ = calc_svc.evaluate(db, loan, s, baseline.metrics, save=False)
        out.append((s, result))
    return out, baseline


def get_owned(db: Session, user: User, scenario_id: uuid.UUID) -> tuple[Scenario, Loan]:
    row = db.execute(
        select(Scenario, Loan).join(Loan, Loan.id == Scenario.loan_id).where(Scenario.id == scenario_id)
    ).first()
    if row is None:
        raise NotFoundError("Scenario not found", code="SCENARIO_NOT_FOUND")
    scenario, loan = row
    if loan.user_id != user.id:
        raise ForbiddenError("You do not have access to this scenario", code="SCENARIO_FORBIDDEN")
    return scenario, loan


def delete(db: Session, scenario: Scenario) -> None:
    db.delete(scenario)
    db.commit()
