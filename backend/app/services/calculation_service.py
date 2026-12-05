"""Persisting engine output.

Execution strategy (spec section 12): load the loan once -> compute entirely
in memory -> persist once (one INSERT for the calculation, one bulk INSERT for
all installments). The engine stays authoritative: reads recompute and only
write when the inputs changed (detected by ``input_hash``).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.db.models import AmortizationEntry, Calculation, Loan, Scenario
from app.engine.amortization import LoanTerms, Schedule
from app.engine.money import to_money
from app.engine.scenario import ScenarioComparison, ScenarioMetrics, ScenarioResult, ScenarioType, run_scenario
from app.services.loan_service import loan_terms

ENGINE_VERSION = "1.1.0"  # 1.1: installment frequency, floating rate, step-up, interest-only


def input_hash(terms: LoanTerms, scenario_type: str, params: Mapping[str, Any]) -> str:
    payload = {
        "engine": ENGINE_VERSION,
        "principal": str(terms.principal),
        "rate": str(terms.annual_rate),
        "months": terms.months,
        "first_payment_date": terms.first_payment_date.isoformat() if terms.first_payment_date else None,
        "emi": str(terms.emi) if terms.emi is not None else None,
        "period_months": terms.period_months,
        "rate_resets": [[c.period, str(c.annual_rate), c.mode] for c in terms.rate_resets],
        "interest_only_months": terms.interest_only_months,
        "step_up_percent": str(terms.step_up_percent),
        "step_up_offset_months": terms.step_up_offset_months,
        "type": scenario_type,
        "params": {k: str(v) for k, v in sorted(params.items())},
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def schedule_rows(schedule: Schedule) -> list[dict[str, Any]]:
    return [inst.rounded() for inst in schedule.installments]


def metrics_dict(m: ScenarioMetrics) -> dict[str, Any]:
    return m.rounded()


def comparison_dict(c: ScenarioComparison | None) -> dict[str, Any]:
    if c is None:
        raise ValueError("scenario result has no baseline comparison")
    return c.rounded()


def _latest(db: Session, scenario_id: uuid.UUID, digest: str) -> Calculation | None:
    return db.scalar(
        select(Calculation)
        .where(Calculation.scenario_id == scenario_id, Calculation.input_hash == digest)
        .order_by(Calculation.created_at.desc())
        .limit(1)
    )


ENTRY_COLUMNS = (
    "id",
    "calculation_id",
    "period",
    "payment_date",
    "opening_balance",
    "emi",
    "interest_component",
    "principal_component",
    "prepayment",
    "total_payment",
    "closing_balance",
    "cumulative_interest",
    "cumulative_principal",
)


def bulk_insert_entries(db: Session, rows: list[dict[str, Any]]) -> None:
    """Write a whole schedule in one round trip.

    On PostgreSQL this uses COPY on the session's own connection (same transaction):
    a 240-row schedule drops from ~57 ms (driver executemany) to a few ms. Other
    databases (SQLite in tests) use a plain executemany.
    """
    conn = db.connection()
    if conn.dialect.name == "postgresql":
        raw = conn.connection.driver_connection
        columns = ", ".join(ENTRY_COLUMNS)
        with raw.cursor() as cur, cur.copy(f"COPY amortization_entries ({columns}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row([row[c] for c in ENTRY_COLUMNS])
    else:
        db.execute(insert(AmortizationEntry), rows)


def persist(db: Session, scenario: Scenario, result: ScenarioResult, digest: str) -> Calculation:
    m = result.metrics
    cmp = result.comparison
    if cmp is None:
        raise RuntimeError("run_scenario always compares against the baseline")
    calc = Calculation(
        id=uuid.uuid4(),
        scenario_id=scenario.id,
        input_hash=digest,
        engine_version=ENGINE_VERSION,
        emi=to_money(m.emi),
        total_interest=to_money(m.total_interest),
        total_principal=to_money(m.total_principal),
        total_payment=to_money(m.total_payment),
        total_cash_outflow=to_money(m.total_cash_outflow),
        months_to_completion=m.months_to_completion,
        interest_saved=to_money(cmp.interest_saved),
        tenure_saved=cmp.tenure_reduction,
    )
    db.add(calc)
    db.flush()
    rows = schedule_rows(result.schedule)
    for row in rows:
        row["id"] = uuid.uuid4()
        row["calculation_id"] = calc.id
    bulk_insert_entries(db, rows)
    return calc


def evaluate(
    db: Session, loan: Loan, scenario: Scenario, baseline: ScenarioMetrics | None = None, *, save: bool = True
) -> tuple[ScenarioResult, Calculation | None, bool]:
    """Run the engine for a scenario; persist when inputs changed. Returns (result, calc, cached)."""
    terms = loan_terms(loan)
    params = dict(scenario.parameters_json or {})
    result = run_scenario(terms, scenario.scenario_type, params, name=scenario.name, baseline=baseline)
    if not save:
        return result, None, False
    digest = input_hash(terms, scenario.scenario_type, params)
    existing = _latest(db, scenario.id, digest)
    if existing is not None:
        return result, existing, True
    calc = persist(db, scenario, result, digest)
    db.commit()
    return result, calc, False


def ensure_baseline(db: Session, loan: Loan) -> Scenario:
    scenario = db.scalar(
        select(Scenario)
        .where(Scenario.loan_id == loan.id, Scenario.scenario_type == ScenarioType.BASELINE.value)
        .order_by(Scenario.created_at)
        .limit(1)
    )
    if scenario is None:
        scenario = Scenario(loan_id=loan.id, name="Baseline", scenario_type="baseline", parameters_json={})
        db.add(scenario)
        db.flush()
    return scenario


def calculate_baseline(db: Session, loan: Loan) -> tuple[ScenarioResult, Calculation, bool, Scenario]:
    scenario = ensure_baseline(db, loan)
    result, calc, cached = evaluate(db, loan, scenario)
    if calc is None:
        raise RuntimeError("evaluate(save=True) always returns a calculation")
    return result, calc, cached, scenario
