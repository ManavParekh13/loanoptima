from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import Loan, Scenario
from app.engine.money import to_money
from app.engine.optimizer import OptimizationConstraints, RankedCandidate, optimize
from app.engine.scenario import ScenarioType
from app.schemas.optimization import OptimizeRequest, OptimizeResponse, RankedStrategyOut
from app.services import calculation_service as calc_svc
from app.services.loan_service import loan_terms


def _out(e: RankedCandidate) -> RankedStrategyOut:
    return RankedStrategyOut(
        rank=e.rank,
        name=e.candidate.name,
        scenario_type=e.candidate.scenario_type.value,
        parameters=e.candidate.parameters,
        feasible=e.feasible,
        score=float(e.score),
        reasons=e.reasons,
        metrics=calc_svc.metrics_dict(e.metrics) if e.metrics else None,
        comparison=calc_svc.comparison_dict(e.comparison) if e.comparison else None,
    )


def _rationale(best: RankedCandidate, preference: str) -> str:
    if best.candidate.scenario_type is ScenarioType.BASELINE or best.comparison is None:
        return (
            "No strategy beats the current plan within your stated cash constraints. "
            "Add a monthly budget, lump sum or market rate to explore alternatives."
        )
    c = best.comparison
    parts = [f"Saves ₹{to_money(c.net_savings):,} net"]
    if c.tenure_reduction > 0:
        parts.append(f"closes {c.tenure_reduction} months earlier")
    if c.extra_monthly_cash > 0:
        parts.append(f"needs ₹{to_money(c.extra_monthly_cash):,} extra per month")
    return (
        f"{best.candidate.name}: "
        + ", ".join(parts)
        + f". Ranked on net savings, tenure reduction and cash-flow headroom ({preference} liquidity preference),"
        " not on interest alone."
    )


def run(db: Session, loan: Loan, req: OptimizeRequest) -> OptimizeResponse:
    constraints = OptimizationConstraints(
        monthly_budget=req.monthly_budget,
        lump_sum_available=req.lump_sum_available,
        annual_lump_sum=req.annual_lump_sum,
        prepayment_penalty_percent=(
            req.prepayment_penalty_percent
            if req.prepayment_penalty_percent is not None
            else loan.prepayment_penalty_percent
        ),
        market_rate=req.market_rate,
        refinance_processing_fee_percent=req.refinance_processing_fee_percent,
        refinance_fixed_fees=req.refinance_fixed_fees,
        foreclosure_penalty_percent=(
            req.foreclosure_penalty_percent
            if req.foreclosure_penalty_percent is not None
            else loan.prepayment_penalty_percent
        ),
        liquidity_preference=req.liquidity_preference,
    )
    result = optimize(loan_terms(loan), constraints)
    best = result.recommended

    saved_id = None
    if req.save_recommendation and best.candidate.scenario_type is not ScenarioType.BASELINE:
        scenario = Scenario(
            loan_id=loan.id,
            name=f"Recommended: {best.candidate.name}"[:120],
            scenario_type=best.candidate.scenario_type.value,
            parameters_json=best.candidate.parameters,
        )
        db.add(scenario)
        db.flush()
        calc_svc.evaluate(db, loan, scenario)
        saved_id = scenario.id

    w = result.weights
    return OptimizeResponse(
        loan_id=loan.id,
        baseline=calc_svc.metrics_dict(result.baseline),
        recommended=_out(best),
        ranked=[_out(e) for e in result.ranked],
        infeasible=[_out(e) for e in result.infeasible],
        weights={"net_savings": float(w[0]), "tenure_reduction": float(w[1]), "liquidity": float(w[2])},
        saved_scenario_id=saved_id,
        rationale=_rationale(best, req.liquidity_preference),
    )
