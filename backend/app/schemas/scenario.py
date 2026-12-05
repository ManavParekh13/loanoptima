from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.schemas.calculation import ComparisonOut, InstallmentOut, MetricsOut

ScenarioTypeLiteral = Literal[
    "baseline",
    "monthly_prepayment",
    "annual_prepayment",
    "one_time_prepayment",
    "emi_increase",
    "tenure_reduction",
    "rate_change",
    "refinancing",
]


class ScenarioCreate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    scenario_type: ScenarioTypeLiteral
    parameters: dict[str, Any] = Field(default_factory=dict)

    @field_validator("parameters")
    @classmethod
    def _small(cls, v: dict[str, Any]) -> dict[str, Any]:
        if len(v) > 20:
            raise PydanticCustomError("INVALID_SCENARIO_PARAMETER", "Too many scenario parameters")
        for key, value in v.items():
            if not isinstance(value, int | float | str | bool) and value is not None:
                raise PydanticCustomError(
                    "INVALID_SCENARIO_PARAMETER", "Scenario parameter {key} must be a scalar", {"key": key}
                )
        return v


class ScenarioOut(BaseModel):
    id: uuid.UUID
    loan_id: uuid.UUID
    name: str
    scenario_type: str
    parameters: dict[str, Any]
    created_at: datetime
    metrics: MetricsOut
    comparison: ComparisonOut
    schedule: list[InstallmentOut] | None = None


class ScenarioList(BaseModel):
    loan_id: uuid.UUID
    baseline: MetricsOut
    items: list[ScenarioOut]
