# LoanOptima

**Loan calculation and optimization engine.** Evaluate repayment scenarios,
model prepayments and EMI restructuring, and find refinancing opportunities,
using deterministic, `Decimal`-exact financial calculations.

> *"Given my current loan, what repayment strategy minimizes my total interest
> cost while remaining financially feasible?"*

React · Python · FastAPI · PostgreSQL · scikit-learn · Docker

---

## What it does

* **Loans.** Create and manage loans:
  * principal, rate, tenure and start date;
  * monthly, quarterly, half-yearly or yearly installments;
  * fixed or floating rate, with dated resets that keep the EMI or keep the
    tenure;
  * level-EMI, step-up or interest-only repayment;
  * the current state of a loan already in progress (outstanding principal,
    remaining months, contractual EMI, prepayment penalty).
* **Exact EMI and amortization.** A full month-by-month schedule with dates,
  interest/principal split, prepayments, and cumulative totals.
* **Scenarios A–H.** Each one branches independently from the unchanged loan:
  baseline, monthly / annual (e.g. every March) / one-time prepayment, EMI
  step-up, tenure reduction, rate change (keep EMI or keep tenure), and
  refinancing with processing fees, other fees and foreclosure penalty.
* **Optimization.** Generates candidate strategies from your monthly budget,
  lump sums and market rate, removes the ones that break the budget or don't
  pay off after penalties and fees, and ranks the rest on **net savings, months
  saved and cash-flow headroom**, not on interest alone.
* **Refinancing analysis.** Deterministic net savings and breakeven month, plus
  an ML **opportunity score** with explained drivers (e.g. `+1.60% rate gap`,
  `₹38.4L balance`). The ML score assists; the calculation decides.
* **Dashboards.** Outstanding-principal trajectory, interest vs principal by
  year, scenario comparison and completion timeline, refinancing alerts.

> **Disclaimer.** LoanOptima provides mathematical simulations and analytical
> estimates for informational purposes. It does not provide financial advice or
> guarantee that refinancing or any repayment strategy will be beneficial.
> Actual loan terms, fees, taxes, lender policies, and market conditions may
> affect the outcome.

## Quick start (Docker)

Requires Docker with Compose v2.

```bash
python3 scripts/make_env.py      # writes .env with random DB password + JWT secret (git-ignored)
docker compose up --build        # db + api (runs migrations) + web
```

* Web app: <http://localhost:8080>
* API docs (Swagger): <http://localhost:8000/docs>
* Health: <http://localhost:8000/api/v1/health> · Ready: `/api/v1/ready`

Optional extras:

```bash
python3 scripts/seed_database.py --base-url http://localhost:8000   # demo user + sample loans (prints a generated password)
python3 scripts/smoke_test.py   --base-url http://localhost:8080    # end-to-end flow through the proxy
make help                                                           # every developer command
```

## Local development

```bash
# Backend (Python 3.12)
cd backend
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
export DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/loanoptima   # or omit for local SQLite
python -m alembic upgrade head
uvicorn app.main:app --reload                        # http://localhost:8000/docs

# Frontend (Node 22)
cd frontend
npm install
npm run dev                                          # http://localhost:5173 (proxies /api to :8000)
```

## Tests

```bash
cd backend && python -m pytest                       # 200 tests: unit, property-based, integration, security, ML, latency
TEST_DATABASE_URL=postgresql+psycopg://... python -m pytest     # same suite against PostgreSQL (CI does this)
cd frontend && npm test                              # Vitest + Testing Library (all pages)
cd frontend && E2E_BASE_URL=http://localhost:8080 npm run e2e   # axe WCAG 2.1 AA audit, light + dark, screenshots in e2e/.screens
make test-docker                                     # backend suite inside the Linux image
```

What is covered:

* **Financial invariants (Hypothesis).** Non-negative balances and components,
  final balance exactly 0, rate monotonicity, prepayments never increase
  interest, a higher EMI never lengthens the tenure, principal conservation,
  determinism.
* **Edge cases.** Zero interest, 1-month tenure, ₹999 crore principal, full
  and over-sized prepayments, EMI larger than the balance, rate resets,
  month-end dates, an EMI that cannot cover interest.
* **API.** The full user flow from section 15 of the spec, every validation
  error path (400/401/403/404/409/429/500 with the standard error body),
  cross-user isolation on every endpoint, caching and cache invalidation.
* **Security.** Hashing, JWT expiry and forgery, refresh-token rotation, re-use
  detection and logout revocation, security headers, CORS, rate limiting
  (including Redis-shared counters and the fallback when Redis is down), and
  that logs never contain passwords, tokens or emails.
* **ML.** Features, invalid input, artifact loading and versioning, metrics
  recorded, probability bounds, determinism, explanations.

## Performance

Target: **calculation API p95 < 100 ms**, measured at 100, 1,000 and 10,000
calculations (`scripts/benchmark.py`, raw results in `docs/benchmarks/`).

Engine, in process (Python 3.12, Windows laptop):

| benchmark | n | p50 ms | p95 ms | p99 ms |
|---|---:|---:|---:|---:|
| baseline schedule | 100 | 1.39 | 3.94 | 5.74 |
| baseline schedule | 1,000 | 1.20 | 3.51 | 4.97 |
| baseline schedule | 10,000 | 1.17 | 3.48 | 5.11 |
| scenario + baseline comparison | 10,000 | 2.33 | 6.19 | 8.54 |
| full optimization (10–12 candidates) | 200 | 11.48 | 30.03 | 37.70 |

HTTP, full Docker stack (API → PostgreSQL, same laptop):

| benchmark | n | p50 ms | p95 ms | p99 ms |
|---|---:|---:|---:|---:|
| `POST /calculate` (inputs changed: engine + persist 240-row schedule) | 100 | 14.91 | 18.59 | 20.40 |
| `POST /calculate` (inputs changed) | 1,000 | 16.24 | 20.83 | 25.21 |
| `POST /calculate` (inputs changed) | 10,000 | 13.94 | 25.22 | 35.10 |
| `POST /calculate` (cache hit, engine re-run) | 10,000 | 7.48 | 11.60 | 14.83 |
| `POST /scenarios` (validate + run + persist) | 1,000 | 17.31 | 22.28 | 26.59 |

Measured from a client container on the Compose network
(`--base-url http://api:8000`). From the Windows host through Docker Desktop's
port proxy, POSTs with a body add about 40–50 ms of transport latency
(Nagle/delayed-ACK in the proxy) that isn't spent in the server. The
`X-Response-Time-ms` header shows server time.

Schedules are written with PostgreSQL `COPY` in the request's transaction.
Profiling showed driver-level `executemany` of the 240 rows was the largest cost
per write.

Reproduce with `make bench` and, with the stack running and rate limiting
disabled for the run (`RATE_LIMIT_PER_MINUTE=0 docker compose up -d api`),
`make bench-api` (or run it from a container on the `loanoptima_default`
network as above).

## Repository layout

```
backend/   FastAPI app
  app/engine/     pure Decimal calculation engine (EMI, amortization, scenarios, optimizer, refinance)
  app/ml/         features, datasets (synthetic or real outcomes), training, outcome export, registry, inference
  app/services/   ownership, persistence, caching
  app/api/        routes + dependencies          app/schemas/  request/response models
  app/core/       config, security, logging, middleware, errors
  app/db/         models + Alembic migrations
  tests/          unit/ integration/ performance/
frontend/  React (Vite) app: pages/, components/, charts/, services/, hooks/, utils/
ml/        models/ (versioned artifacts), evaluation/, training/, notebooks/ (model walkthrough), data/ (git-ignored)
docs/      architecture.md · api.md · calculation-engine.md · database.md · ml.md
scripts/   benchmark · seed_database · smoke_test · backup/restore · clean_room · make_env
```

## Engineering principles

1. The calculation engine comes first; financial logic is the core product.
2. Calculations are deterministic and use `Decimal`, with a single
   ROUND_HALF_UP-to-paise rounding at the output.
3. The backend is authoritative; React never re-does financial math.
4. ML assists, it doesn't decide. Synthetic training data is labelled as such everywhere.
5. Financial invariants are tested, rather than chasing line coverage.
6. Performance is measured before any latency claim is made.
7. Security by default: per-user ownership on every endpoint, no secrets in the repo,
   15-minute access tokens with rotating, revocable refresh tokens.
8. Clean-room reproducible: `make clean-room` wipes everything and rebuilds with `docker compose up --build`.

## License

MIT, see [LICENSE](LICENSE).
