/**
 * Display formatting only. No financial arithmetic happens in the browser:
 * every amount shown is an already-rounded value from the API.
 */

const inr = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 });
const inr0 = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });
const num = new Intl.NumberFormat('en-IN');

export const formatINR = (v) => (v === null || v === undefined ? '—' : inr.format(v));
export const formatINR0 = (v) => (v === null || v === undefined ? '—' : inr0.format(v));
export const formatNumber = (v) => (v === null || v === undefined ? '—' : num.format(v));
export const formatPercent = (v, digits = 2) => (v === null || v === undefined ? '—' : `${Number(v).toFixed(digits)}%`);

/** Compact Indian notation for axis ticks: ₹38.4L, ₹2.5Cr, ₹35K. */
export function formatCompactINR(v) {
  if (v === null || v === undefined) return '—';
  const a = Math.abs(v);
  const s = v < 0 ? '-' : '';
  if (a >= 1e7) return `${s}₹${(a / 1e7).toFixed(a >= 1e8 ? 0 : 1)}Cr`;
  if (a >= 1e5) return `${s}₹${(a / 1e5).toFixed(a >= 1e6 ? 0 : 1)}L`;
  if (a >= 1e3) return `${s}₹${(a / 1e3).toFixed(0)}K`;
  return `${s}₹${a.toFixed(0)}`;
}

export function formatMonths(m) {
  if (m === null || m === undefined) return '—';
  const y = Math.floor(m / 12);
  const r = m % 12;
  if (!y) return `${r} mo`;
  return r ? `${y} yr ${r} mo` : `${y} yr`;
}

export function formatDate(iso) {
  if (!iso) return '—';
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
}

export const SCENARIO_LABELS = {
  baseline: 'Baseline',
  monthly_prepayment: 'Monthly prepayment',
  annual_prepayment: 'Annual prepayment',
  one_time_prepayment: 'One-time prepayment',
  emi_increase: 'EMI increase',
  tenure_reduction: 'Tenure reduction',
  rate_change: 'Interest rate change',
  refinancing: 'Refinancing',
};

export const LOAN_TYPES = {
  fixed_rate: 'Fixed-rate',
  home: 'Home',
  personal: 'Personal',
  vehicle: 'Vehicle',
  education: 'Education',
  other: 'Other',
};

/** Group schedule rows by year of the loan for the yearly breakdown chart (sums of API values, display only). */
export function groupByYear(entries) {
  const out = [];
  for (const e of entries) {
    const idx = Math.floor((e.period - 1) / 12);
    if (!out[idx]) out[idx] = { year: `Y${idx + 1}`, interest: 0, principal: 0 };
    out[idx].interest += e.interest_component;
    out[idx].principal += e.principal_component + e.prepayment;
  }
  return out.map((r) => ({ ...r, interest: Math.round(r.interest), principal: Math.round(r.principal) }));
}
