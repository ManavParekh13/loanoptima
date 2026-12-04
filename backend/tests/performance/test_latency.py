"""Latency guards. Full p50/p95/p99 benchmarks across 100/1k/10k runs live in
scripts/benchmark.py; these tests keep regressions from slipping into CI."""

import os
import random
import statistics
import time
from decimal import Decimal

import pytest

from app.engine.amortization import LoanTerms, generate_schedule
from app.engine.optimizer import OptimizationConstraints, optimize

pytestmark = pytest.mark.performance


def p95(samples):
    return statistics.quantiles(samples, n=100)[94]


def test_engine_schedule_p95_well_under_budget():
    rng = random.Random(1)
    samples = []
    for _ in range(300):
        terms = LoanTerms(Decimal(rng.randint(100_000, 20_000_000)), Decimal(f"{rng.uniform(6, 14):.2f}"), 360)
        t0 = time.perf_counter()
        generate_schedule(terms)
        samples.append((time.perf_counter() - t0) * 1000)
    assert p95(samples) < 25, f"engine p95 {p95(samples):.1f}ms"


def test_full_optimization_p95_under_100ms():
    rng = random.Random(2)
    c = OptimizationConstraints(
        monthly_budget=Decimal(10_000), lump_sum_available=Decimal(200_000), market_rate=Decimal("7.5")
    )
    samples = []
    for _ in range(40):
        terms = LoanTerms(Decimal(rng.randint(1_000_000, 10_000_000)), Decimal("9"), 240)
        t0 = time.perf_counter()
        optimize(terms, c)
        samples.append((time.perf_counter() - t0) * 1000)
    assert p95(samples) < 100, f"optimize p95 {p95(samples):.1f}ms"


@pytest.mark.skipif(
    bool(os.environ.get("TEST_DATABASE_URL")),
    reason="network latency to an external DB dominates; measured with scripts/benchmark.py instead",
)
def test_calculate_api_p95_under_100ms(client, auth):
    ids = []
    for i in range(5):
        r = client.post(
            "/api/v1/loans",
            headers=auth,
            json={
                "name": f"p{i}",
                "principal": 5_000_000 + i,
                "annual_interest_rate": 8.5,
                "tenure_months": 360,
                "start_date": "2026-01-01",
            },
        )
        ids.append(r.json()["id"])
    samples = []
    for i in range(100):
        lid = ids[i % 5]
        client.put(f"/api/v1/loans/{lid}", headers=auth, json={"annual_interest_rate": 7 + (i % 50) / 10})
        t0 = time.perf_counter()
        r = client.post(f"/api/v1/loans/{lid}/calculate", headers=auth)
        samples.append((time.perf_counter() - t0) * 1000)
        assert r.status_code == 200
    assert p95(samples) < 100, f"calculate p95 {p95(samples):.1f}ms"
