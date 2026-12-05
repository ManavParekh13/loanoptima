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
};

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
  return e;
}

function toPayload(f, isEdit) {
  const out = { name: f.name.trim(), start_date: f.start_date, loan_type: f.loan_type };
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
        for (const k of Object.keys(EMPTY)) f[k] = l[k] === null || l[k] === undefined ? '' : String(l[k]);
        setForm(f);
      })
      .catch(setApiError)
      .finally(() => setLoading(false));
  }, [isEdit, loanId]);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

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
        subtitle="Fixed-rate amortizing loan. For a loan already in progress, enter what is still outstanding."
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
            <Field label="Start date" htmlFor="start_date" error={errors.start_date} hint="Disbursement date; first EMI is one month later">
              {input('start_date', { type: 'date' })}
            </Field>
            <Field label="EMI frequency" htmlFor="emi_frequency" hint="Monthly is supported today">
              <select id="emi_frequency" value="monthly" disabled>
                <option value="monthly">Monthly</option>
              </select>
            </Field>
          </div>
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
