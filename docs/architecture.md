# Architecture

```
            Browser
               │  HTTPS
   ┌───────────▼────────────┐
   │  web  (nginx, :8080)   │  static React build + reverse proxy /api → api
   └───────────┬────────────┘
               │
   ┌───────────▼────────────────────────────────────────────┐
   │  api  (FastAPI / uvicorn, :8000)                        │
   │  middleware: CORS → request-id/logging/security headers │
   │              → rate limit                               │
   │  routes  auth · loans · scenarios · optimize · refinance│
   │     │                                                   │
   │  services (ownership, persistence, caching)             │
   │     │                         │                         │
   │  engine (pure Decimal)     ml (scikit-learn)            │
   │  EMI · amortization ·      features · registry ·        │
   │  scenarios · optimizer     predict + explanations       │
   └─────┬──────────────────────────────────────────────────┘
         │ SQLAlchemy / psycopg
   ┌─────▼──────────────┐
   │  db (PostgreSQL 16) │  users · loans · scenarios · calculations ·
   └────────────────────┘  amortization_entries · refinancing_predictions
```

## Layers

**React UI (`frontend/`)** handles presentation and interaction only. It never
computes EMI, interest or savings; every number shown comes from the API.
Client-side checks only mirror API rules for faster feedback. Pages:
Dashboard, Loan form, Loan details (charts and amortization table), Scenario
builder, Optimization, Refinancing.

**API (`backend/app/api`)** handles HTTP concerns only: request and response
schemas (`app/schemas`), auth dependencies and status codes. It uses one error
contract for every failure.

**Services (`backend/app/services`)** load the loan once, check ownership,
call the engine, persist results in a single transaction and map them to
schemas.

**Engine (`backend/app/engine`)** is pure, deterministic Python using
`Decimal`. It has no framework or DB imports, so it can be unit- and
property-tested without HTTP. See [calculation-engine.md](calculation-engine.md).

**ML (`backend/app/ml`)** builds features with the engine and loads versioned
artifacts. It returns a score and drivers but never the final decision. See
[ml.md](ml.md).

## Request lifecycle: `POST /loans/{id}/calculate`

1. Middleware assigns `X-Request-ID`, starts a timer and applies the rate limit.
2. `get_current_user` decodes the JWT and loads the user. `owned_loan` loads
   the loan and returns 403 if someone else owns it.
3. `calculation_service.calculate_baseline` maps the loan to `LoanTerms`, runs
   the engine in memory and computes the `input_hash`.
4. If a calculation with that hash exists, it is returned (`cached: true`).
   Otherwise one INSERT adds the calculation and one PostgreSQL `COPY` writes
   the whole schedule in the same transaction, followed by a commit.
5. The response is serialized with money rounded once. One JSON access-log
   line records `request_id, endpoint, method, status_code, duration_ms, user_id`.

## Security

| Concern | Implementation |
|---|---|
| Passwords | PBKDF2-SHA256, 390k iterations, per-user salt, constant-time compare; login does a dummy verify for unknown emails to equalise timing |
| Auth | JWT (HS256) access tokens with expiry and a `type` claim; the secret comes from the environment, and the app refuses to start in production with the dev default |
| Authorization | every loan and scenario route resolves ownership (403 for another user's resource); list endpoints filter by `user_id` |
| Input | Pydantic schemas plus engine validation; amounts are bounded; scenario parameters must be scalars and at most 20 keys |
| Transport and headers | CORS allow-list, `X-Content-Type-Options`, `X-Frame-Options: DENY`, CSP, `Referrer-Policy`, HSTS in production; nginx adds a SPA-appropriate CSP |
| Abuse | per-IP fixed-window rate limits, tighter on auth |
| Secrets | none in the repo; `.env` is git-ignored; `make env` / `scripts/make_env.py` generate random secrets |
| Logging | structured JSON; never passwords, tokens, secrets or emails (tested) |
| Containers | non-root users, read-only API filesystem, `no-new-privileges`, DB not published to the host |
| CI | ruff (with bandit rules), bandit, pip-audit, npm audit and gitleaks |

## Observability

* `GET /api/v1/health` for liveness and `GET /api/v1/ready` for the DB and
  model; both are used by Docker health checks.
* JSON logs on stdout include `request_id`, which is also returned to clients
  in `X-Request-ID` and in every error body.
* `X-Response-Time-ms` header on every response.

## Performance

Strategy: load once, compute in memory, persist once. No cache or task queue,
because profiling shows the engine takes about 1–3 ms per schedule. Redis
holds only the rate-limit counters. Measured
numbers are in the README and in `docs/benchmarks/`.

## Deliberate limitations

* Rate limiting uses fixed one-minute windows per client IP. With `REDIS_URL`
  set (as in Docker Compose) the counters are shared by every worker and
  replica. If Redis is unreachable the API keeps serving and counts in
  process, logging a warning.
* Refresh tokens live in `localStorage`. The strict CSP blocks the usual
  injection routes. An httpOnly cookie would need CSRF protection and a
  same-site deployment; that is the next step if the threat model needs it.
* Two tabs refreshing at the same instant can look like token re-use and end
  the session. The client shares one refresh per tab and picks up a pair
  another tab already rotated, which makes this rare.
* Step-up and interest-only cannot be combined on one loan. Tenure reduction
  scenarios apply to level-EMI loans only (prepay or raise the EMI instead).
* The ML model is trained on synthetic data and must be retrained on real
  outcomes before its score means anything beyond the engine's rule.
