# Calculation engine

`backend/app/engine/` is pure Python: no I/O, no clock, no randomness, no
framework imports. Every API number comes from here. Identical inputs always
produce identical outputs (`tests/unit/test_properties.py::test_determinism`).

| Module | Responsibility |
|---|---|
| `money.py` | `Decimal` context (34 significant digits), conversions, the single rounding rule |
| `emi.py` | EMI formulas (level, step-up), installment frequency, core input validation |
| `amortization.py` | `LoanTerms`, `RateChange`, `EmiChange`, and the one schedule loop |
| `prepayment.py` | Monthly / annual / one-time / composite prepayment plans |
| `restructuring.py` | EMI step-up, tenure reduction, rate reset helpers |
| `refinance.py` | Deterministic refinancing comparison (fees, penalty, breakeven) |
| `scenario.py` | Scenario types A–H → engine levers → metrics + comparison vs baseline |
| `optimizer.py` | Candidate generation, feasibility filtering, ranking |

## Precision and rounding

* All arithmetic is `decimal.Decimal` inside `ENGINE_CONTEXT` (precision 34).
  Binary floats never take part in an authoritative calculation; float inputs
  are converted through `str` so `8.5` becomes exactly `Decimal("8.5")`.
* Intermediate values (EMI, interest per period, balances) stay at full precision.
* **One rounding policy, applied only at the output boundary:** `to_money()`
  rounds `ROUND_HALF_UP` to 2 decimal places (paise). Cumulative columns are
  rounded from full-precision sums, not summed from rounded rows.
* The API sends money as JSON numbers that are already rounded (for example `43391.16`).

## Formulas

```
m   = months per installment (1 monthly, 3 quarterly, 6 half-yearly, 12 yearly)
r   = annual_interest_rate / 100 · m / 12         (rate per installment)
n   = tenure_months / m                           (number of installments)
EMI = P · r · (1 + r)^n / ((1 + r)^n − 1)        (r > 0)
EMI = P / n                                       (r = 0)
```

Step-up loans raise the installment by `g = 1 + s/100` every 12 months. The
first installment `E` solves

```
P = E · Σ_{k=1..n} g^(y_k) · v^k,   v = 1/(1 + r),   y_k = ⌊(offset + (k−1)·m) / 12⌋
```

where `offset` is how far a loan in progress already is into its current
step-up year. The engine refuses a step-up so steep that the early installments
would not cover interest (`NEGATIVE_AMORTIZATION` on `step_up_percent`).

Reference values covered by tests:

* ₹10,00,000 at 12% over 60 months, quarterly → **₹67,215.71** per quarter.
* ₹50,00,000 at 9% over 240 months with a 2% yearly step-up → **₹39,197.68**,
  rising to ₹57,103.62 in year 20.

Reference: ₹50,00,000 at 8.5% over 240 months → EMI **₹43,391.16**, total
interest **₹54,13,878.80** (covered by tests).

## The schedule loop

The loop runs once per installment. Each installment covers `m` months.
Everything outside the engine stays in months, so a lever in month `t`
applies to the installment that covers `t`:

* a prepayment in month 5 of a quarterly loan is paid with installment 2;
* a monthly prepayment of X becomes 3X per quarterly installment.

For each installment, starting from the opening balance `B`:

```
interest   = B · r
if B + interest ≤ EMI (+ 0.001 tolerance):  principal = B         # final / early-closure payment
else if EMI ≤ interest:                     reject NEGATIVE_AMORTIZATION
else:                                       principal = EMI − interest
prepayment = min(planned prepayment, B − principal)               # capped at payoff
closing    = B − principal − prepayment
total_payment = interest + principal + prepayment
```

* A closing residue below 0.001 (a tenth of a paisa, left over from
  34-digit arithmetic) is settled in the same period, so the final balance is
  exactly 0.
* Rate resets apply from a given period. `keep_emi` holds the EMI so the tenure
  moves. `keep_tenure` recomputes the EMI over the planned remaining months.
* EMI step-ups multiply the EMI from a given period.
* Contractual features sit on `LoanTerms`, and scenario levers layer on top of
  them:
  * Floating-rate resets (`rate_resets`, each `keep_emi` or `keep_tenure`).
    A scenario rate change in the same month wins.
  * An interest-only phase (`interest_only_months`). Those installments pay
    interest only. At its end the EMI is set to repay the balance left over the
    remaining tenure, so a prepayment during the phase lowers it.
  * An annual step-up (`step_up_percent`, `step_up_offset_months`).
* Metrics stay monthly:
  * `months_to_completion` = installments × `m`;
  * `monthly_cash_requirement` = largest installment / `m` + recurring monthly
    prepayments;
  * the refinancing breakeven is reported in months.
* The loop refuses to run past 1,200 periods (`SCHEDULE_DOES_NOT_CONVERGE`).
* Payment dates use calendar-month arithmetic with day clamping
  (31 Jan → 28/29 Feb → 31 Mar).

### Loans in progress

`LoanTerms` describes the state a schedule starts from. For an existing loan
the service layer passes `outstanding_principal`, `remaining_months` and the
next due date: `start_date + (tenure − remaining + m)` months. The service layer
also positions contractual features relative to today:

* the interest-only months still left;
* the months already elapsed in the current step-up year;
* dated floating-rate resets mapped to the month of the first installment due
  on or after each reset date. If a contractual
EMI is stored it is used as is; otherwise the engine computes one.

## Scenarios (immutable branching)

Scenarios never change the loan. Each one is
`run_scenario(baseline_terms, type, params)` and is compared against a fresh
baseline run.

| Type | Parameters | Lever |
|---|---|---|
| `baseline` | — | none |
| `monthly_prepayment` | `amount`, `start_period=1`, `end_period?`, optional `one_time_amount`/`one_time_period`, `prepayment_penalty_percent?` | `MonthlyPrepayment` (+ `OneTimePrepayment`) |
| `annual_prepayment` | `amount`, `month?` (1–12, calendar), `start_period=12`, `prepayment_penalty_percent?` | `AnnualPrepayment` |
| `one_time_prepayment` | `amount`, `period=1`, `prepayment_penalty_percent?` | `OneTimePrepayment` |
| `emi_increase` | `percent`, `effective_period=1` | `EmiChange` |
| `tenure_reduction` | `target_months` (< remaining) | EMI override = EMI(target) |
| `rate_change` | `new_rate`, `effective_period=1`, `mode=keep_emi\|keep_tenure` | `RateChange` |
| `refinancing` | `new_rate`, `new_tenure_months?`, `processing_fee_percent`, `fixed_fees`, `foreclosure_penalty_percent`, `finance_fees` | new `LoanTerms` + upfront costs |

Business rule: any single prepayment amount larger than the outstanding
principal is **rejected** with `PREPAYMENT_EXCEEDS_OUTSTANDING`. Inside the
loop, a prepayment that would overshoot the remaining balance is **capped**,
so the loan closes exactly.

### Metrics

`total_interest`, `total_principal`, `total_prepayment`, `total_payment`,
`upfront_costs` (refinancing fees paid up front), `prepayment_penalties`,
`total_cash_outflow` (the sum of the three), `months_to_completion`,
`monthly_cash_requirement` (highest EMI plus any recurring monthly
prepayment), `largest_lump_sum`, `completion_date`.

Comparison against the baseline: `interest_saved`, `principal_saved` (negative
when fees are financed into a new loan), `tenure_reduction`,
`cash_outflow_saved` = **`net_savings`**, and `extra_monthly_cash`.

## Refinancing (deterministic)

```
foreclosure = outstanding · foreclosure_penalty%
processing  = outstanding · processing_fee%
fees        = processing + fixed_fees + foreclosure
new loan    = outstanding (+ fees if financed) at new_rate over new_tenure (default: remaining)
net_savings = current total payments − (new total payments + fees paid upfront)
breakeven   = first month where cumulative (current − new) payments ≥ upfront fees
```

## Optimization

1. **Generate** candidates from the borrower's constraints: monthly
   prepayments at 50% and 100% of the monthly budget; EMI +5/10/20%; the
   shortest tenure whose EMI fits the budget (binary search); a one-time lump
   sum; an annual lump sum; monthly budget plus lump sum combined; and
   refinancing if a lower market rate is given.
2. **Filter**: a candidate is infeasible if it needs more extra monthly cash
   than the budget, needs a lump sum larger than what is available, fails engine
   validation, or has no positive net saving after penalties and fees.
   Infeasible candidates are returned with their reasons.
3. **Rank** the feasible ones:

```
score = w_s · net_savings / best_net_savings
      + w_t · tenure_reduction / best_tenure_reduction
      + w_l · (1 − cash_utilisation)
```

| liquidity preference | w_s | w_t | w_l |
|---|---|---|---|
| low (maximise savings) | 0.70 | 0.20 | 0.10 |
| balanced (default) | 0.50 | 0.20 | 0.30 |
| high (keep cash free) | 0.35 | 0.15 | 0.50 |

`cash_utilisation` is the share of the stated budget or lump sum that a
strategy uses. The baseline is always feasible (score `w_l`), so when nothing
beats it the recommendation is to keep the current plan. Ties are broken by
net savings, then by name, so the ranking is deterministic.

## Invariants under test

`tests/unit/test_properties.py` uses Hypothesis across random principals,
rates (0–30%), tenures (1–360) and prepayments:

* Schedule: `opening_balance ≥ 0`, `closing_balance ≥ 0`, `principal_component ≥ 0`, `interest_component ≥ 0`, final balance exactly 0
* P1 rate monotonicity: a higher rate never lowers total interest
* P2 prepayment benefit: a valid prepayment never raises total interest
* P3 EMI acceleration: a higher EMI never lengthens the tenure
* P4 non-negativity: the balance never goes negative
* P5 principal conservation: principal repaid equals the original principal (±0.01)
* Determinism

Edge cases with explicit unit tests: zero interest, a 1-month tenure,
₹999 crore principal, full prepayment equal to the balance, prepayment larger
than the balance (capped in the loop, rejected at the API), EMI larger than the
balance (early closure), rate resets, negative or missing inputs, and
month-end dates.
