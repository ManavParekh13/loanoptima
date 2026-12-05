# API reference

Base URL: `/api/v1`. Interactive docs: `/docs` (Swagger) and `/redoc`. The
OpenAPI schema is at `/api/v1/openapi.json`.

* JSON in and out. Money is a JSON number already rounded to 2 dp (ROUND_HALF_UP).
* Authenticate with `Authorization: Bearer <access_token>` from register/login.
* Every response carries `X-Request-ID`. Send your own (`[A-Za-z0-9._-]{1,64}`) to trace a request across systems.

## Error contract

Every error uses the same shape and never includes a stack trace:

```json
{ "error": { "code": "INVALID_LOAN_PARAMETER",
             "message": "Interest rate must be greater than or equal to zero",
             "request_id": "4f0c…", "field": "annual_interest_rate" } }
```

| Status | When | Example codes |
|---|---|---|
| 400 | invalid input (body, query, path, scenario parameters, engine rules) | `INVALID_LOAN_PARAMETER`, `VALIDATION_ERROR`, `INVALID_SCENARIO_PARAMETER`, `PREPAYMENT_EXCEEDS_OUTSTANDING`, `NEGATIVE_AMORTIZATION`, `INVALID_PASSWORD` |
| 401 | missing, invalid or expired token; bad credentials | `AUTH_REQUIRED`, `INVALID_TOKEN`, `INVALID_CREDENTIALS` |
| 403 | the resource belongs to another user | `LOAN_FORBIDDEN`, `SCENARIO_FORBIDDEN` |
| 404 | not found | `LOAN_NOT_FOUND`, `SCENARIO_NOT_FOUND`, `NOT_FOUND` |
| 409 | duplicate email | `EMAIL_TAKEN` |
| 429 | rate limit (120/min per IP; 20/min for `POST /auth/*`) | `RATE_LIMITED` (+ `Retry-After`) |
| 500 | unexpected error (logged with the request ID) | `INTERNAL_ERROR` |

## Endpoints

### Health
| | |
|---|---|
| `GET /health` | liveness → `{"status": "healthy"}` |
| `GET /ready` | readiness → `{"status":"ready","database":"ok","ml_model":"ok"}`; 503 if the DB is down (ML is optional) |

### Auth
| | |
|---|---|
| `POST /auth/register` `{email, password}` | 201 → `{access_token, token_type, expires_in, refresh_token, refresh_expires_in, user}` |
| `POST /auth/login` `{email, password}` | 200 → same shape |
| `POST /auth/refresh` `{refresh_token}` | 200 → a new pair; the presented refresh token is spent. Re-presenting a spent token → 401 `REFRESH_TOKEN_REUSED` and the whole session is revoked |
| `POST /auth/logout` `{refresh_token}` | 204; ends that session: its refresh tokens and its access tokens stop working immediately |
| `GET /auth/me` | current user |

Sessions: access tokens are JWTs valid for 15 minutes (`JWT_EXPIRE_MINUTES`)
and carry the session id (`sid`). Refresh tokens are random, single-use,
valid for 14 days (`REFRESH_TOKEN_DAYS`) and stored only as SHA-256 hashes.
Every authenticated request checks that its session has not been revoked.

### Loans (owner-only)
| | |
|---|---|
| `POST /loans` | create (201). Body: `name, principal, annual_interest_rate, tenure_months, start_date` (required), plus optional `outstanding_principal` (defaults to principal), `remaining_months` (defaults to tenure), `emi`, `loan_type`, `prepayment_penalty_percent`, `property_value`, and the structure fields below |
| `GET /loans?limit=50&offset=0` | `{items, total, limit, offset}`; each item has a computed `summary` |
| `GET /loans/{loan_id}` | loan + `summary {emi, current_installment, installment_months, remaining_interest, remaining_payment, months_to_completion, next_payment_date, completion_date}` |
| `PUT /loans/{loan_id}` | partial update; re-validated as a whole |
| `DELETE /loans/{loan_id}` | 204; cascades to scenarios, calculations and predictions |
| `POST /loans/{loan_id}/calculate` | deterministic baseline → `{calculation_id, scenario_id, cached, engine_version, metrics, next_payment_date}` |
| `GET /loans/{loan_id}/amortization` | `{calculation_id, metrics, entries[]}`, the full month-by-month schedule |

Loan structure fields (all optional; defaults give a fixed-rate monthly level-EMI loan):

| Field | Values | Notes |
|---|---|---|
| `emi_frequency` | `monthly` · `quarterly` · `half_yearly` · `yearly` | tenure and remaining tenure must be whole installments |
| `rate_type` | `fixed` · `floating` | |
| `rate_resets` | `[{effective_date, annual_interest_rate}]` | floating only; unique dates; resets on or before the next due date set today's rate |
| `reset_policy` | `keep_emi` · `keep_tenure` | what a reset changes |
| `repayment_type` | `amortizing` · `step_up` · `interest_only` | |
| `step_up_percent` | 0–50 | `step_up` only: the installment rises this much every 12 months |
| `interest_only_months` | ≥ 1, < tenure | `interest_only` only; counted from `start_date` |

`summary.emi` is the installment once amortizing (for interest-only loans, the
EMI after the interest-only phase); `summary.current_installment` is what the
next installment actually is. Tenures, scenario periods and metrics are always
in months, whatever the frequency.

Installment fields: `period` (installment number), `payment_date, opening_balance, emi,
interest_component, principal_component, prepayment, total_payment,
closing_balance, cumulative_interest, cumulative_principal`.

### Scenarios
| | |
|---|---|
| `POST /loans/{loan_id}/scenarios?include_schedule=false` | `{name?, scenario_type, parameters}`; validated by the engine before anything is stored |
| `GET /loans/{loan_id}/scenarios` | `{baseline (metrics), items[]}`, each item with `metrics` and `comparison` |
| `GET /scenarios/{scenario_id}?include_schedule=true` | one scenario with its schedule |
| `DELETE /scenarios/{scenario_id}` | 204 |

Scenario types and parameters are listed in [calculation-engine.md](calculation-engine.md#scenarios-immutable-branching).

```bash
curl -X POST $API/loans/$LOAN/scenarios -H "Authorization: Bearer $T" -H 'Content-Type: application/json' \
  -d '{"scenario_type":"annual_prepayment","parameters":{"amount":50000,"month":3}}'
```

`comparison` = `{interest_saved, principal_saved, tenure_reduction, cash_outflow_saved, net_savings, extra_monthly_cash}`.

### Optimization
`POST /loans/{loan_id}/optimize`

```json
{ "monthly_budget": 10000, "lump_sum_available": 200000, "annual_lump_sum": 0,
  "market_rate": 7.6, "refinance_processing_fee_percent": 0.5, "refinance_fixed_fees": 0,
  "prepayment_penalty_percent": null, "foreclosure_penalty_percent": null,
  "liquidity_preference": "balanced", "save_recommendation": false }
```

The response contains `baseline`, `recommended`, `ranked[]` (feasible, with
`rank`, `score`, `metrics` and `comparison`), `infeasible[]` (with `reasons`),
`weights`, `rationale`, `saved_scenario_id` (when `save_recommendation` is
true) and `disclaimer`. Penalty fields left as `null` default to the loan's
`prepayment_penalty_percent`.

### Refinancing
`POST /loans/{loan_id}/refinancing-analysis`

```json
{ "market_rate": 7.6, "new_tenure_months": null, "processing_fee_percent": 0.5,
  "fixed_fees": 10000, "foreclosure_penalty_percent": null, "finance_fees": false }
```

The response contains deterministic figures (`current_emi`, `new_emi`,
`current_total_interest`, `new_total_interest`, `gross_interest_saving`, a
fee breakdown, `net_savings`, `breakeven_month` and the authoritative
`worthwhile`), plus `recommendation` and
`ml {available, opportunity_score, opportunity_level, confidence, model_version, model_type, training_data, drivers[], note}`,
`prediction_id` and `disclaimer`. Each call is recorded in
`refinancing_predictions` together with its model inputs. `training_data` and
`note` come from the served model's metadata (`SYNTHETIC` today).

| | |
|---|---|
| `GET /loans/{loan_id}/refinancing-analyses?limit=20` | recent analyses with any recorded `outcome` |
| `PUT /refinancing-analyses/{prediction_id}/outcome` `{refinanced, realized_net_savings?, refinanced_on?, notes?}` | record or update what actually happened. `realized_net_savings` is required when `refinanced` is true and not allowed otherwise. The response includes `worthwhile`: the training label, or `null` when the loan was not refinanced. Owner only (403/404) |

## Disclaimer

LoanOptima provides mathematical simulations and analytical estimates for
informational purposes. It does not provide financial advice or guarantee that
refinancing or any repayment strategy will be beneficial. Actual loan terms,
fees, taxes, lender policies, and market conditions may affect the outcome.
