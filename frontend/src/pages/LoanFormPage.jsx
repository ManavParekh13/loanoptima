import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ErrorBanner, Field, Loading, PageHeader } from '../components/ui';
import { api } from '../services/api';
import { LOAN_TYPES } from '../utils/format';

const today = new Date().toISOString().slice(0, 10);

const EMPTY = {
  name: '',
  principal: '',
  outstanding_principal: '',
  annual_interest_rate: '',
  tenure_months: '',
  remaining_months: '',
  emi: '',
  start_date: today,
  loan_type: 'home',
  prepayment_penalty_percent: '0',
  property_value: '',
  emi_frequency: 'monthly',
  repayment_type: 'amortizing',
  step_up_percent: '',
  interest_only_months: '',
  rate_type: 'fixed',
  reset_policy: 'keep_emi',
  rate_resets: [],
};

export const FREQUENCIES = { monthly: ['Monthly', 1], quarterly: ['Quarterly', 3], half_yearly: ['Half-yearly', 6], yearly: ['Yearly', 12] };
const REPAYMENT = { amortizing: 'Level EMI', step_up: 'Step-up EMI (rises every year)', interest_only: 'Interest-only, then EMI' };
const SCALARS = Object.keys(EMPTY).filter((k) => k !== 'rate_resets');

const NUMERIC = ['principal', 'outstanding_principal', 'annual_interest_rate', 'emi', 'prepayment_penalty_percent', 'property_value'];
const INTEGER = ['tenure_months', 'remaining_months'];

/** Client-side checks give fast feedback; the API re-validates everything and is authoritative. */
export function validateLoan(f) {
  const e = {};
  if (!f.name.trim()) e.name = 'Give the loan a name';
  const p = Number(f.principal);
  if (f.principal === '' || !(p > 0)) e.principal = 'Principal must be greater than zero';
  if (f.annual_interest_rate === '' || Number(f.annual_interest_rate) < 0) e.annual_interest_rate = 'Interest rate must be greater than or equal to zero';
  else if (Number(f.annual_interest_rate) > 100) e.annual_interest_rate = 'Interest rate must not exceed 100';
  const n = Number(f.tenure_months);
  if (!Number.isInteger(n) || n < 1) e.tenure_months = 'Tenure must be at least 1 month';
  if (f.outstanding_principal !== '' && Number(f.outstanding_principal) > p) e.outstanding_principal = 'Cannot exceed the original principal';
  if (f.outstanding_principal !== '' && !(Number(f.outstanding_principal) > 0)) e.outstanding_principal = 'Must be greater than zero';
  if (f.remaining_months !== '') {
    const r = Number(f.remaining_months);
    if (!Number.isInteger(r) || r < 1) e.remaining_months = 'Must be at least 1 month';
    else if (r > n) e.remaining_months = 'Cannot exceed the original tenure';
  }
  if (f.emi !== '' && !(Number(f.emi) > 0)) e.emi = 'EMI must be greater than zero';
  if (!f.start_date) e.start_date = 'Pick the loan start date';

  const [freqLabel, every] = FREQUENCIES[f.emi_frequency] || FREQUENCIES.monthly;
  if (every > 1 && !e.tenure_months && n % every) e.tenure_months = `${freqLabel} installments need a tenure in multiples of ${every} months`;
  if (every > 1 && f.remaining_months !== '' && !e.remaining_months && Number(f.remaining_months) % every) e.remaining_months = `Must be a multiple of ${every} months`;
  if (f.repayment_type === 'step_up') {
    const pct = Number(f.step_up_percent);
    if (f.step_up_percent === '' || !(pct > 0) || pct > 50) e.step_up_percent = 'Yearly step-up must be between 0 and 50%';
  }
  if (f.repayment_type === 'interest_only') {
    const io = Number(f.interest_only_months);
    if (f.interest_only_months === '' || !Number.isInteger(io) || io < 1) e.interest_only_months = 'Enter the interest-only period in months';
    else if (io >= n) e.interest_only_months = 'Must be shorter than the tenure';
    else if (io % every) e.interest_only_months = `Must be a multiple of ${every} months`;
  }
  if (f.rate_type === 'floating') {
    const seen = new Set();
    f.rate_resets.forEach((r, i) => {
      if (!r.effective_date || r.annual_interest_rate === '' || Number(r.annual_interest_rate) < 0 || Number(r.annual_interest_rate) > 100) e[`reset_${i}`] = 'Enter a date and a rate between 0 and 100';
      else if (seen.has(r.effective_date)) e[`reset_${i}`] = 'Two resets share this date';
      seen.add(r.effective_date);
    });
  }
  return e;
}

export function toPayload(f, isEdit) {
  const out = {
    name: f.name.trim(),
    start_date: f.start_date,
    loan_type: f.loan_type,
    emi_frequency: f.emi_frequency,
    repayment_type: f.repayment_type,
    step_up_percent: f.repayment_type === 'step_up' ? Number(f.step_up_percent) : 0,
    interest_only_months: f.repayment_type === 'interest_only' ? parseInt(f.interest_only_months, 10) : 0,
    rate_type: f.rate_type,
    reset_policy: f.reset_policy,
    rate_resets: f.rate_type === 'floating' ? f.rate_resets.map((r) => ({ effective_date: r.effective_date, annual_interest_rate: Number(r.annual_interest_rate) })) : [],
  };
  for (const k of NUMERIC) if (f[k] !== '') out[k] = Number(f[k]);
  for (const k of INTEGER) if (f[k] !== '') out[k] = parseInt(f[k], 10);
  if (isEdit) for (const k of ['emi', 'property_value']) if (f[k] === '') out[k] = null;
  return out;
}

export default function LoanFormPage() {
  const { loanId } = useParams();
  const isEdit = Boolean(loanId);
  const nav = useNavigate();
  const [form, setForm] = useState(EMPTY);
  const [errors, setErrors] = useState({});
  const [apiError, setApiError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(isEdit);

  useEffect(() => {
    if (!isEdit) return;
    api
      .getLoan(loanId)
      .then((l) => {
        const f = { ...EMPTY };
        for (const k of SCALARS) f[k] = l[k] === null || l[k] === undefined ? '' : String(l[k]);
        if (l.repayment_type !== 'step_up') f.step_up_percent = '';
        if (l.repayment_type !== 'interest_only') f.interest_only_months = '';
        f.rate_resets = (l.rate_resets || []).map((r) => ({ effective_date: r.effective_date, annual_interest_rate: String(r.annual_interest_rate) }));
        setForm(f);
      })
      .catch(setApiError)
      .finally(() => setLoading(false));
  }, [isEdit, loanId]);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const setReset = (i, k) => (e) =>
    setForm((f) => ({ ...f, rate_resets: f.rate_resets.map((r, j) => (j === i ? { ...r, [k]: e.target.value } : r)) }));
  const addReset = () => setForm((f) => ({ ...f, rate_resets: [...f.rate_resets, { effective_date: '', annual_interest_rate: '' }] }));
  const removeReset = (i) => setForm((f) => ({ ...f, rate_resets: f.rate_resets.filter((_, j) => j !== i) }));

  async function submit(e) {
    e.preventDefault();
    const v = validateLoan(form);
    setErrors(v);
    if (Object.keys(v).length) return;
    setBusy(true);
    setApiError(null);
    try {
      const saved = isEdit ? await api.updateLoan(loanId, toPayload(form, true)) : await api.createLoan(toPayload(form, false));
      nav(`/loans/${saved.id}`);
    } catch (err) {
      setApiError(err);
      if (err.field) setErrors((x) => ({ ...x, [err.field]: err.message }));
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <Loading />;

  const input = (k, props = {}) => (
    <input id={k} value={form[k]} onChange={set(k)} aria-invalid={Boolean(errors[k])} {...props} />
  );

  return (
    <>
      <PageHeader
        title={isEdit ? 'Edit loan' : 'Add a loan'}
        subtitle="Fixed or floating rate, any installment frequency. For a loan already in progress, enter what is still outstanding."
        back={isEdit ? { to: `/loans/${loanId}`, label: 'Loan details' } : { to: '/', label: 'Dashboard' }}
      />
      <form className="card form" onSubmit={submit} noValidate>
        <ErrorBanner error={apiError} />
        <fieldset>
          <legend>Loan</legend>
          <div className="grid grid--2">
            <Field label="Loan name" htmlFor="name" error={errors.name}>
              {input('name', { placeholder: 'e.g. Home loan – HDFC', maxLength: 120 })}
            </Field>
            <Field label="Loan type" htmlFor="loan_type">
              <select id="loan_type" value={form.loan_type} onChange={set('loan_type')}>
                {Object.entries(LOAN_TYPES).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Principal (₹)" htmlFor="principal" error={errors.principal}>
              {input('principal', { type: 'number', min: 1, step: '0.01', inputMode: 'decimal', placeholder: '5000000' })}
            </Field>
            <Field label="Annual interest rate (%)" htmlFor="annual_interest_rate" error={errors.annual_interest_rate}>
              {input('annual_interest_rate', { type: 'number', min: 0, max: 100, step: '0.01', inputMode: 'decimal', placeholder: '8.5' })}
            </Field>
            <Field label="Tenure (months)" htmlFor="tenure_months" error={errors.tenure_months} hint="20 years = 240 months">
              {input('tenure_months', { type: 'number', min: 1, max: 1200, step: 1, inputMode: 'numeric', placeholder: '240' })}
            </Field>
            <Field label="Start date" htmlFor="start_date" error={errors.start_date} hint="Disbursement date; the first installment is one period later">
              {input('start_date', { type: 'date' })}
            </Field>
            <Field label="Installment frequency" htmlFor="emi_frequency">
              <select id="emi_frequency" value={form.emi_frequency} onChange={set('emi_frequency')}>
                {Object.entries(FREQUENCIES).map(([k, [label]]) => (
                  <option key={k} value={k}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        </fieldset>
        <fieldset>
          <legend>Repayment and rate</legend>
          <div className="grid grid--2">
            <Field label="Repayment" htmlFor="repayment_type">
              <select id="repayment_type" value={form.repayment_type} onChange={set('repayment_type')}>
                {Object.entries(REPAYMENT).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            {form.repayment_type === 'step_up' && (
              <Field label="Yearly step-up (%)" htmlFor="step_up_percent" error={errors.step_up_percent} hint="The installment rises by this much every 12 months">
                {input('step_up_percent', { type: 'number', min: 0, max: 50, step: '0.1', inputMode: 'decimal', placeholder: '3' })}
              </Field>
            )}
            {form.repayment_type === 'interest_only' && (
              <Field label="Interest-only period (months)" htmlFor="interest_only_months" error={errors.interest_only_months} hint="Counted from the start date; e.g. a construction period">
                {input('interest_only_months', { type: 'number', min: 1, step: 1, inputMode: 'numeric', placeholder: '24' })}
              </Field>
            )}
            <Field label="Interest rate type" htmlFor="rate_type">
              <select id="rate_type" value={form.rate_type} onChange={set('rate_type')}>
                <option value="fixed">Fixed</option>
                <option value="floating">Floating (rate resets)</option>
              </select>
            </Field>
            {form.rate_type === 'floating' && (
              <Field label="When the rate changes" htmlFor="reset_policy" hint="Lenders usually keep the EMI and extend the tenure">
                <select id="reset_policy" value={form.reset_policy} onChange={set('reset_policy')}>
                  <option value="keep_emi">Keep EMI, change tenure</option>
                  <option value="keep_tenure">Keep tenure, change EMI</option>
                </select>
              </Field>
            )}
          </div>
          {form.rate_type === 'floating' && (
            <div className="resets">
              <p className="muted small">
                Rate resets: past ones set today’s rate; future ones model an expected change. The rate above applies until the first reset.
              </p>
              {form.rate_resets.map((r, i) => (
                <div className="resets__row" key={i} role="group" aria-label={`Rate reset ${i + 1}`}>
                  <Field label="Effective from" htmlFor={`reset_date_${i}`} error={errors[`reset_${i}`]}>
                    <input id={`reset_date_${i}`} type="date" value={r.effective_date} onChange={setReset(i, 'effective_date')} aria-invalid={Boolean(errors[`reset_${i}`])} />
                  </Field>
                  <Field label="New rate (%)" htmlFor={`reset_rate_${i}`}>
                    <input id={`reset_rate_${i}`} type="number" min="0" max="100" step="0.01" inputMode="decimal" value={r.annual_interest_rate} onChange={setReset(i, 'annual_interest_rate')} />
                  </Field>
                  <button type="button" className="btn btn--sm btn--ghost" onClick={() => removeReset(i)} aria-label={`Remove rate reset ${i + 1}`}>
                    Remove
                  </button>
                </div>
              ))}
              <button type="button" className="btn btn--sm" onClick={addReset}>
                + Add rate reset
              </button>
            </div>
          )}
        </fieldset>
        <fieldset>
          <legend>Current state (optional)</legend>
          <div className="grid grid--2">
            <Field label="Outstanding principal (₹)" htmlFor="outstanding_principal" error={errors.outstanding_principal} hint="Leave blank for a new loan">
              {input('outstanding_principal', { type: 'number', min: 1, step: '0.01', inputMode: 'decimal' })}
            </Field>
            <Field label="Remaining tenure (months)" htmlFor="remaining_months" error={errors.remaining_months} hint="Leave blank for a new loan">
              {input('remaining_months', { type: 'number', min: 1, step: 1, inputMode: 'numeric' })}
            </Field>
            <Field label="Existing EMI (₹)" htmlFor="emi" error={errors.emi} hint="If your lender’s EMI differs; otherwise computed">
              {input('emi', { type: 'number', min: 1, step: '0.01', inputMode: 'decimal' })}
            </Field>
            <Field label="Prepayment penalty (%)" htmlFor="prepayment_penalty_percent" error={errors.prepayment_penalty_percent} hint="Charged on prepaid amounts / foreclosure">
              {input('prepayment_penalty_percent', { type: 'number', min: 0, max: 100, step: '0.01', inputMode: 'decimal' })}
            </Field>
            <Field label="Property value (₹)" htmlFor="property_value" hint="Optional; used for loan-to-value context">
              {input('property_value', { type: 'number', min: 1, step: '0.01', inputMode: 'decimal' })}
            </Field>
          </div>
        </fieldset>
        <div className="btn-row btn-row--end">
          <button type="button" className="btn btn--ghost" onClick={() => nav(-1)}>
            Cancel
          </button>
          <button type="submit" className="btn btn--primary" disabled={busy}>
            {busy ? 'Saving…' : isEdit ? 'Save changes' : 'Create loan'}
          </button>
        </div>
      </form>
    </>
  );
}
