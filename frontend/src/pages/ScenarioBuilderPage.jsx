import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { ScenarioComparisonChart } from '../charts/LoanCharts';
import { EmptyState, ErrorBanner, Field, Loading, LoanTabs, PageHeader } from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { api } from '../services/api';
import { SCENARIO_LABELS, formatINR0, formatMonths } from '../utils/format';

/** Parameter controls per scenario type. Names match the API's scenario parameters. */
export const SCENARIO_FIELDS = {
  monthly_prepayment: [
    { key: 'amount', label: 'Extra payment per month (₹)', placeholder: '5000', required: true },
    { key: 'start_period', label: 'Starting installment #', placeholder: '1', integer: true },
  ],
  annual_prepayment: [
    { key: 'amount', label: 'Lump sum per year (₹)', placeholder: '50000', required: true },
    { key: 'month', label: 'Calendar month (1–12)', placeholder: '3 = March', integer: true },
  ],
  one_time_prepayment: [
    { key: 'amount', label: 'Lump sum (₹)', placeholder: '200000', required: true },
    { key: 'period', label: 'Paid with installment #', placeholder: '18', integer: true, required: true },
  ],
  emi_increase: [
    { key: 'percent', label: 'EMI increase (%)', placeholder: '10', required: true },
    { key: 'effective_period', label: 'From installment #', placeholder: '1', integer: true },
  ],
  tenure_reduction: [{ key: 'target_months', label: 'Target remaining tenure (months)', placeholder: '180', integer: true, required: true }],
  rate_change: [
    { key: 'new_rate', label: 'New annual rate (%)', placeholder: '7.5', required: true },
    { key: 'effective_period', label: 'From installment #', placeholder: '1', integer: true },
    { key: 'mode', label: 'After the reset', select: { keep_emi: 'Keep EMI, change tenure', keep_tenure: 'Keep tenure, change EMI' } },
  ],
  refinancing: [
    { key: 'new_rate', label: 'New lender rate (%)', placeholder: '7.6', required: true },
    { key: 'new_tenure_months', label: 'New tenure (months)', placeholder: 'same as remaining', integer: true },
    { key: 'processing_fee_percent', label: 'Processing fee (%)', placeholder: '0.5' },
    { key: 'fixed_fees', label: 'Legal / other fees (₹)', placeholder: '10000' },
    { key: 'foreclosure_penalty_percent', label: 'Foreclosure penalty (%)', placeholder: '0' },
  ],
};

export function buildParams(type, values) {
  const params = {};
  for (const f of SCENARIO_FIELDS[type] || []) {
    const v = values[f.key];
    if (v === undefined || v === '') continue;
    params[f.key] = f.select ? v : f.integer ? parseInt(v, 10) : Number(v);
  }
  return params;
}

export default function ScenarioBuilderPage() {
  const { loanId } = useParams();
  const loan = useAsync(() => api.getLoan(loanId), [loanId]);
  const list = useAsync(() => api.listScenarios(loanId), [loanId]);
  const [type, setType] = useState('monthly_prepayment');
  const [name, setName] = useState('');
  const [values, setValues] = useState({});
  const [penalty, setPenalty] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [lastId, setLastId] = useState(null);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const parameters = buildParams(type, values);
    if (penalty !== '' && type.endsWith('prepayment')) parameters.prepayment_penalty_percent = Number(penalty);
    try {
      const s = await api.createScenario(loanId, { name: name || undefined, scenario_type: type, parameters });
      setLastId(s.id);
      setName('');
      setValues({});
      await list.reload();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  async function remove(id) {
    try {
      await api.deleteScenario(id);
      await list.reload();
    } catch (err) {
      setError(err);
    }
  }

  if (loan.loading) return <Loading />;
  if (loan.error) return <ErrorBanner error={loan.error} onRetry={loan.reload} />;

  const items = list.data?.items || [];
  const nonBaseline = items.filter((s) => s.scenario_type !== 'baseline');
  const rows = list.data
    ? [{ id: 'baseline', name: 'Baseline (current plan)', metrics: list.data.baseline }, ...nonBaseline]
    : [];

  return (
    <>
      <PageHeader title={loan.data.name} subtitle="Scenario builder — each scenario branches from the unchanged loan" back={{ to: '/', label: 'Dashboard' }} />
      <LoanTabs loanId={loanId} active="scenarios" />

      <div className="grid grid--sidebar">
        <form className="card form" onSubmit={submit} noValidate aria-labelledby="new-scn">
          <h2 id="new-scn" className="h3">
            New scenario
          </h2>
          <Field label="Strategy" htmlFor="scenario_type">
            <select
              id="scenario_type"
              value={type}
              onChange={(e) => {
                setType(e.target.value);
                setValues({});
                setError(null);
              }}
            >
              {Object.keys(SCENARIO_FIELDS).map((k) => (
                <option key={k} value={k}>
                  {SCENARIO_LABELS[k]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Name (optional)" htmlFor="scn-name">
            <input id="scn-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder={SCENARIO_LABELS[type]} />
          </Field>
          {SCENARIO_FIELDS[type].map((f) => (
            <Field key={f.key} label={f.label + (f.required ? '' : ' (optional)')} htmlFor={`p-${f.key}`} error={error?.field === f.key ? error.message : null}>
              {f.select ? (
                <select id={`p-${f.key}`} value={values[f.key] || Object.keys(f.select)[0]} onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}>
                  {Object.entries(f.select).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  id={`p-${f.key}`}
                  type="number"
                  step={f.integer ? 1 : 'any'}
                  inputMode={f.integer ? 'numeric' : 'decimal'}
                  placeholder={f.placeholder}
                  required={f.required}
                  value={values[f.key] ?? ''}
                  onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
                />
              )}
            </Field>
          ))}
          {type.endsWith('prepayment') && (
            <Field label="Prepayment penalty (%) (optional)" htmlFor="p-penalty" hint={`Loan default: ${loan.data.prepayment_penalty_percent}%`}>
              <input id="p-penalty" type="number" step="any" min="0" max="100" value={penalty} onChange={(e) => setPenalty(e.target.value)} />
            </Field>
          )}
          <ErrorBanner error={error} />
          <button className="btn btn--primary btn--block" type="submit" disabled={busy}>
            {busy ? 'Calculating…' : 'Add scenario'}
          </button>
        </form>

        <div className="stack">
          {list.loading && <Loading label="Calculating scenarios…" />}
          <ErrorBanner error={list.error} onRetry={list.reload} />
          {list.data && nonBaseline.length === 0 && (
            <EmptyState title="No scenarios yet">Add a strategy on the left to compare it side by side with your current plan.</EmptyState>
          )}
          {list.data && nonBaseline.length > 0 && (
            <>
              <section className="card" aria-labelledby="cmp-h">
                <h2 id="cmp-h" className="h3">
                  Side-by-side comparison
                </h2>
                <div className="table-wrap" tabIndex={0} role="region" aria-label="Scenario comparison table">
                  <table className="table">
                    <thead>
                      <tr>
                        <th scope="col">Scenario</th>
                        <th scope="col" className="num">EMI</th>
                        <th scope="col" className="num">Monthly cash</th>
                        <th scope="col" className="num">Total interest</th>
                        <th scope="col" className="num">Interest saved</th>
                        <th scope="col" className="num">Net savings</th>
                        <th scope="col" className="num">Tenure</th>
                        <th scope="col" className="num">Months saved</th>
                        <th scope="col"><span className="sr-only">Actions</span></th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="row--baseline">
                        <th scope="row">Baseline (current plan)</th>
                        <td className="num">{formatINR0(list.data.baseline.emi)}</td>
                        <td className="num">{formatINR0(list.data.baseline.monthly_cash_requirement)}</td>
                        <td className="num">{formatINR0(list.data.baseline.total_interest)}</td>
                        <td className="num">—</td>
                        <td className="num">—</td>
                        <td className="num">{formatMonths(list.data.baseline.months_to_completion)}</td>
                        <td className="num">—</td>
                        <td />
                      </tr>
                      {nonBaseline.map((s) => (
                        <tr key={s.id} className={s.id === lastId ? 'row--new' : ''}>
                          <th scope="row">
                            {s.name}
                            <div className="muted small">{SCENARIO_LABELS[s.scenario_type]}</div>
                          </th>
                          <td className="num">{formatINR0(s.metrics.emi)}</td>
                          <td className="num">{formatINR0(s.metrics.monthly_cash_requirement)}</td>
                          <td className="num">{formatINR0(s.metrics.total_interest)}</td>
                          <td className={`num ${s.comparison.interest_saved > 0 ? 'pos' : s.comparison.interest_saved < 0 ? 'neg' : ''}`}>
                            {formatINR0(s.comparison.interest_saved)}
                          </td>
                          <td className={`num ${s.comparison.net_savings > 0 ? 'pos' : s.comparison.net_savings < 0 ? 'neg' : ''}`}>
                            {formatINR0(s.comparison.net_savings)}
                          </td>
                          <td className="num">{formatMonths(s.metrics.months_to_completion)}</td>
                          <td className="num">{s.comparison.tenure_reduction}</td>
                          <td>
                            <button type="button" className="btn btn--ghost btn--sm" onClick={() => remove(s.id)} aria-label={`Delete scenario ${s.name}`}>
                              Delete
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="muted small">
                  Net savings subtract prepayment penalties and refinancing fees from the interest saved.
                </p>
              </section>
              <div className="grid grid--2 charts">
                <ScenarioComparisonChart rows={rows} measure="interest" highlight={lastId} />
                <ScenarioComparisonChart rows={rows} measure="months" highlight={lastId} />
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
