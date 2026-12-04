# Database

PostgreSQL 16 is the single source of truth. The schema is defined in
`backend/app/db/models.py` (SQLAlchemy 2.0) and managed by Alembic
(`backend/app/db/migrations`).

Conventions: UUID primary keys; foreign keys with `ON DELETE CASCADE` and an
index on every FK column; `NOT NULL` unless a value is genuinely optional;
`CHECK` constraints for financial invariants; `created_at`/`updated_at`
audit timestamps. Money is `NUMERIC(18,2)` and rates are `NUMERIC(7,4)`. No
floats are stored.

## Tables

### users
| column | type | notes |
|---|---|---|
| id | uuid PK | |
| email | varchar(320) | unique index, stored lower-case |
| password_hash | varchar(255) | `pbkdf2_sha256$iterations$salt$hash` |
| created_at, updated_at | timestamptz | |

### loans
| column | type | constraint |
|---|---|---|
| id | uuid PK | |
| user_id | uuid FK → users | indexed |
| name | varchar(120) | |
| principal | numeric(18,2) | > 0 |
| outstanding_principal | numeric(18,2) | > 0 and ≤ principal |
| annual_interest_rate | numeric(7,4) | 0 – 100 |
| tenure_months | int | 1 – 1200 |
| remaining_months | int | 1 – tenure_months |
| emi | numeric(18,2) null | > 0; contractual EMI if known (otherwise computed) |
| emi_frequency | varchar(16) | `monthly` |
| start_date | date | |
| loan_type | varchar(32) | fixed_rate, home, personal, vehicle, education, other |
| prepayment_penalty_percent | numeric(7,4) | 0 – 100 |
| property_value | numeric(18,2) null | for loan-to-value context |
| created_at, updated_at | timestamptz | |

### scenarios
| column | type | notes |
|---|---|---|
| id | uuid PK | |
| loan_id | uuid FK → loans | indexed, cascade |
| name | varchar(120) | |
| scenario_type | varchar(32) | CHECK in the 8 scenario types |
| parameters_json | json | validated by the engine before insert |
| created_at | timestamptz | |

### calculations
A persisted engine run for a scenario.

| column | type | notes |
|---|---|---|
| id | uuid PK | |
| scenario_id | uuid FK → scenarios | indexed, cascade |
| input_hash | varchar(64) | SHA-256 of engine version + loan terms + scenario params |
| engine_version | varchar(16) | |
| emi, total_interest, total_principal, total_payment, total_cash_outflow | numeric(18,2) | ≥ 0 |
| months_to_completion | int | > 0 |
| interest_saved | numeric(18,2) | vs baseline |
| tenure_saved | int | vs baseline |
| created_at | timestamptz | |

Index `(scenario_id, input_hash)` supports the cache lookup.

### amortization_entries
One row per installment of a calculation. Columns: `period`, `payment_date`,
`opening_balance`, `emi`, `interest_component`, `principal_component`,
`prepayment`, `total_payment`, `closing_balance`, `cumulative_interest`,
`cumulative_principal`. Unique `(calculation_id, period)`. CHECK constraints
require every balance and component to be non-negative.

### refinancing_predictions
Audit trail of every refinancing analysis: `current_rate`, `market_rate`,
`opportunity_score` (0–1 or null if the model was unavailable),
`opportunity_level`, `estimated_savings` (gross), `net_savings`,
`deterministic_worthwhile`, `confidence`, `model_version`, `created_at`.

## Caching rule: the engine stays authoritative

`calculations` and `amortization_entries` are a cache and a history, never the
source of truth. On every read the engine recomputes (about 1–3 ms). A new
calculation row plus a bulk insert of its schedule is written only when
`input_hash` changes, for example after the loan's rate is edited. Writing a
calculation takes one INSERT for the calculation and one `COPY` for all
installments (a 240-row driver `executemany` was the largest cost per write).
There are no N+1 writes.

## Migrations

```bash
cd backend
DATABASE_URL=postgresql+psycopg://... python -m alembic upgrade head
python -m alembic downgrade base       # fully reversible
python -m alembic check                # models and migrations in sync (CI enforces)
```

The API container runs `alembic upgrade head` on start
(`docker-entrypoint.sh`; disable with `RUN_MIGRATIONS=0`).

## Backups

```bash
make backup                              # pg_dump | gzip → backups/loanoptima-<UTC stamp>.sql.gz
make restore FILE=backups/<file>.sql.gz
```

Dumps are plain SQL with `--clean --if-exists --no-owner`, so they can be
restored into a fresh database.
