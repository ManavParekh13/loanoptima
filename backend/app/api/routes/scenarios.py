from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.dependencies import DB, CurrentUser, OwnedLoan
from app.schemas.scenario import ScenarioCreate, ScenarioList, ScenarioOut
from app.services import calculation_service as calc_svc
from app.services import scenario_service

router = APIRouter(tags=["scenarios"])


@router.post("/loans/{loan_id}/scenarios", response_model=ScenarioOut, status_code=status.HTTP_201_CREATED)
def create_scenario(
    body: ScenarioCreate,
    loan: OwnedLoan,
    db: DB,
    include_schedule: Annotated[bool, Query()] = False,
) -> ScenarioOut:
    scenario, result = scenario_service.create(db, loan, body)
    return scenario_service.to_out(scenario, result, include_schedule)


@router.get("/loans/{loan_id}/scenarios", response_model=ScenarioList)
def list_scenarios(loan: OwnedLoan, db: DB) -> ScenarioList:
    items, baseline = scenario_service.list_for_loan(db, loan)
    return ScenarioList(
        loan_id=loan.id,
        baseline=calc_svc.metrics_dict(baseline.metrics),
        items=[scenario_service.to_out(s, r) for s, r in items],
    )


@router.get("/scenarios/{scenario_id}", response_model=ScenarioOut)
def get_scenario(
    scenario_id: uuid.UUID,
    user: CurrentUser,
    db: DB,
    include_schedule: Annotated[bool, Query()] = True,
) -> ScenarioOut:
    scenario, loan = scenario_service.get_owned(db, user, scenario_id)
    result, _, _ = calc_svc.evaluate(db, loan, scenario)
    return scenario_service.to_out(scenario, result, include_schedule)


@router.delete("/scenarios/{scenario_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_scenario(scenario_id: uuid.UUID, user: CurrentUser, db: DB) -> Response:
    scenario, _ = scenario_service.get_owned(db, user, scenario_id)
    scenario_service.delete(db, scenario)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
