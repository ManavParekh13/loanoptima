/**
 * JSDoc shapes of the API payloads (see docs/api.md). Money fields are JSON
 * numbers already rounded to 2 dp by the backend.
 *
 * @typedef {Object} LoanSummary
 * @property {number} emi
 * @property {number} remaining_interest
 * @property {number} remaining_payment
 * @property {number} months_to_completion
 * @property {string} next_payment_date
 * @property {string|null} completion_date
 *
 * @typedef {Object} Loan
 * @property {string} id
 * @property {string} name
 * @property {number} principal
 * @property {number} outstanding_principal
 * @property {number} annual_interest_rate
 * @property {number} tenure_months
 * @property {number} remaining_months
 * @property {number|null} emi
 * @property {string} start_date
 * @property {string} loan_type
 * @property {number} prepayment_penalty_percent
 * @property {LoanSummary} summary
 *
 * @typedef {Object} Installment
 * @property {number} period
 * @property {string|null} payment_date
 * @property {number} opening_balance
 * @property {number} emi
 * @property {number} interest_component
 * @property {number} principal_component
 * @property {number} prepayment
 * @property {number} total_payment
 * @property {number} closing_balance
 * @property {number} cumulative_interest
 * @property {number} cumulative_principal
 *
 * @typedef {Object} Metrics
 * @property {number} emi
 * @property {number} total_interest
 * @property {number} total_cash_outflow
 * @property {number} months_to_completion
 * @property {number} monthly_cash_requirement
 *
 * @typedef {Object} Comparison
 * @property {number} interest_saved
 * @property {number} tenure_reduction
 * @property {number} net_savings
 * @property {number} extra_monthly_cash
 */

export {};
