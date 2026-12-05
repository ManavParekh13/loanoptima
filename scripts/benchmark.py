"""Latency benchmark for LoanOptima (spec: calculation API p95 < 100 ms).

Two modes:

  engine  - pure in-process engine timings (no HTTP, no DB)
            python scripts/benchmark.py engine --counts 100 1000 10000

  api     - real HTTP against a running stack (e.g. docker compose up)
            python scripts/benchmark.py api --base-url http://localhost:8000 --counts 100 1000 10000

API mode registers a throwaway user, creates loans with varied terms and
measures, per request count N:
  * calculate_cold - POST /loans/{id}/calculate on a loan whose inputs changed
                     (engine run + 1 calculation row + bulk insert of the schedule)
  * calculate_warm - repeat POST /calculate (cache hit, engine still re-runs)
  * scenario       - POST /loans/{id}/scenarios (validate + run + persist)
and reports p50/p95/p99. Results are printed as a Markdown table and optionally
written to JSON (--out). Only stdlib + httpx are required.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import secrets
import statistics
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

TARGET_P95_MS = 100.0


def pct(samples: list[float], p: float) -> float:
    s = sorted(samples)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(name: str, n: int, samples: list[float]) -> dict:
    return {
        "name": name,
        "n": n,
        "p50_ms": round(pct(samples, 50), 2),
        "p95_ms": round(pct(samples, 95), 2),
        "p99_ms": round(pct(samples, 99), 2),
        "mean_ms": round(statistics.fmean(samples), 2),
        "max_ms": round(max(samples), 2),
    }


def random_terms(rng: random.Random) -> tuple[int, str, int]:
    return rng.randint(100_000, 20_000_000), f"{rng.uniform(6, 14):.2f}", rng.choice([60, 120, 180, 240, 300, 360])


# ----------------------------------------------------------------------------- engine


def bench_engine(counts: list[int], seed: int) -> list[dict]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app.engine.amortization import LoanTerms, generate_schedule
    from app.engine.optimizer import OptimizationConstraints, optimize
    from app.engine.scenario import run_scenario

    rng = random.Random(seed)
    results = []
    for n in counts:
        base, scen = [], []
        for _ in range(n):
            p, r, m = random_terms(rng)
            terms = LoanTerms(Decimal(p), Decimal(r), m)
            t0 = time.perf_counter()
            generate_schedule(terms)
            base.append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            run_scenario(terms, "monthly_prepayment", {"amount": 5000})
            scen.append((time.perf_counter() - t0) * 1000)
        results += [summarize("engine_schedule", n, base), summarize("engine_scenario_vs_baseline", n, scen)]
    opt = []
    for _ in range(min(200, max(counts))):
        p, r, m = random_terms(rng)
        t0 = time.perf_counter()
        optimize(LoanTerms(Decimal(p), Decimal(r), m),
                 OptimizationConstraints(monthly_budget=Decimal(10_000), lump_sum_available=Decimal(200_000),
                                         market_rate=Decimal("7.5")))
        opt.append((time.perf_counter() - t0) * 1000)
    results.append(summarize("engine_optimize_full", len(opt), opt))
    return results


# ----------------------------------------------------------------------------- api


def bench_api(base_url: str, counts: list[int], seed: int, loans: int) -> list[dict]:
    import httpx

    rng = random.Random(seed)
    c = httpx.Client(base_url=base_url.rstrip("/") + "/api/v1", timeout=30)
    email = f"bench-{secrets.token_hex(6)}@example.com"
    password = secrets.token_urlsafe(16) + "1a"
    r = c.post("/auth/register", json={"email": email, "password": password})
    r.raise_for_status()
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    ids = []
    for i in range(loans):
        p, rate, m = random_terms(rng)
        r = c.post("/loans", json={"name": f"bench-{i}", "principal": p, "annual_interest_rate": float(rate),
                                   "tenure_months": m, "start_date": "2026-01-15"})
        r.raise_for_status()
        ids.append(r.json()["id"])

    def timed(method: str, url: str, **kw) -> float:
        t0 = time.perf_counter()
        resp = c.request(method, url, **kw)
        dt = (time.perf_counter() - t0) * 1000
        if resp.status_code >= 400:
            raise RuntimeError(f"{method} {url} -> {resp.status_code}: {resp.text[:200]}")
        return dt

    results = []
    for n in counts:
        cold, warm, scen = [], [], []
        for i in range(n):
            lid = ids[i % len(ids)]
            # change an input so the next calculate is a cache miss (engine + persist)
            c.put(f"/loans/{lid}", json={"annual_interest_rate": round(rng.uniform(6, 14), 2)}).raise_for_status()
            cold.append(timed("POST", f"/loans/{lid}/calculate"))
            warm.append(timed("POST", f"/loans/{lid}/calculate"))
            if i < min(n, 1000):
                scen.append(timed("POST", f"/loans/{lid}/scenarios",
                                  json={"scenario_type": "monthly_prepayment", "parameters": {"amount": 5000}}))
        results += [summarize("api_calculate_cold", n, cold), summarize("api_calculate_warm", n, warm),
                    summarize("api_scenario_create", len(scen), scen)]
        print(f"  done n={n}", file=sys.stderr)
    for lid in ids:
        c.delete(f"/loans/{lid}")
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["engine", "api"])
    ap.add_argument("--counts", type=int, nargs="+", default=[100, 1000, 10000])
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--loans", type=int, default=20)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    rows = bench_engine(args.counts, args.seed) if args.mode == "engine" else bench_api(
        args.base_url, args.counts, args.seed, args.loans)

    print(f"\n| benchmark | n | p50 ms | p95 ms | p99 ms | mean ms | max ms | p95 < {TARGET_P95_MS:.0f} ms |")
    print("|---|---:|---:|---:|---:|---:|---:|:---:|")
    for r in rows:
        ok = "yes" if r["p95_ms"] < TARGET_P95_MS else "NO"
        print(f"| {r['name']} | {r['n']} | {r['p50_ms']} | {r['p95_ms']} | {r['p99_ms']} | {r['mean_ms']} | "
              f"{r['max_ms']} | {ok} |")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({
            "mode": args.mode, "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "python": platform.python_version(), "machine": platform.machine(), "results": rows,
        }, indent=2))


if __name__ == "__main__":
    main()
