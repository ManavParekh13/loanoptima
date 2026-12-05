import { useState } from 'react';
import PastAnalyses from '../components/PastAnalyses';
import { useParams, useSearchParams } from 'react-router-dom';
import { ErrorBanner, Field, Loading, LoanTabs, PageHeader, StatCard } from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { api } from '../services/api';
import { formatINR, formatINR0, formatMonths, formatPercent } from '../utils/format';

function ScoreMeter({ score, level }) {
  const pct = Math.round(score * 100);
  return (
    <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label="ML opportunity score">
      <div className="meter__track">
        <div className="meter__fill" style={{ width: `${pct}%` }} />
        <span className="meter__tick" style={{ left: '40%' }} aria-hidden="true" />
        <span className="meter__tick" style={{ left: '70%' }} aria-hidden="true" />
      </div>
      <div className="meter__labels small muted" aria-hidden="true">
        <span>Low</span>
        <span>Medium</span>
        <span>High</span>
      </div>
      <div className="meter__value">
        <strong>{score.toFixed(2)}</strong> <span className={`badge badge--${level.toLowerCase()}`}>{level}</span>
      </div>
    </div>
  );
}

export default function RefinancingPage() {
  const { loanId } = useParams();
  const [search] = useSearchParams();
  const loan = useAsync(() => api.getLoan(loanId), [loanId]);
  const [form, setForm] = useState({
    market_rate: search.get('market') || '',
    new_tenure_months: '',
    processing_fee_percent: '0.5',
    fixed_fees: '10000',
    foreclosure_penalty_percent: '',
    finance_fees: false,
  });
  const [res, setRes] = useState(null);
  const [historyKey, setHistoryKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }));

  async function submit(e) {
    e.preventDefault();
    if (form.market_rate === '') {
      setError({ message: 'Enter the rate a new lender is offering' });
      return;
    }
    setBusy(true);
    setError(null);
    const p = { finance_fees: form.finance_fees };
    for (const k of ['market_rate', 'processing_fee_percent', 'fixed_fees', 'foreclosure_penalty_percent']) if (form[k] !== '') p[k] = Number(form[k]);
    if (form.new_tenure_months !== '') p.new_tenure_months = parseInt(form.new_tenure_months, 10);
    try {
      setRes(await api.refinance(loanId, p));
      setHistoryKey((k) => k + 1);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  if (loan.loading) return <Loading />;
  if (loan.error) return <ErrorBanner error={loan.error} onRetry={loan.reload} />;
  const l = loan.data;

  return (
    <>
      <PageHeader title={l.name} subtitle="Refinancing — compare your loan against a new lender’s offer, fees included" back={{ to: '/', label: 'Dashboard' }} />
      <LoanTabs loanId={loanId} active="refinance" />
      <div className="grid grid--sidebar">
        <form className="card form" onSubmit={submit} noValidate aria-labelledby="ref-h">
          <h2 id="ref-h" className="h3">
            New offer
          </h2>
          <p className="muted small">
            Current: {formatPercent(l.annual_interest_rate)}, {formatINR0(l.outstanding_principal)} outstanding, {formatMonths(l.remaining_months)} left.
          </p>
          <Field label="Offered rate (%)" htmlFor="market_rate">
            <input id="market_rate" type="number" min="0" max="100" step="any" inputMode="decimal" required value={form.market_rate} onChange={set('market_rate')} />
          </Field>
          <Field label="New tenure (months)" htmlFor="new_tenure_months" hint="Blank keeps your remaining tenure">
            <input id="new_tenure_months" type="number" min="1" step="1" value={form.new_tenure_months} onChange={set('new_tenure_months')} />
          </Field>
          <div className="grid grid--2">
            <Field label="Processing fee (%)" htmlFor="processing_fee_percent">
              <input id="processing_fee_percent" type="number" min="0" step="any" value={form.processing_fee_percent} onChange={set('processing_fee_percent')} />
            </Field>
            <Field label="Legal / other fees (₹)" htmlFor="fixed_fees">
              <input id="fixed_fees" type="number" min="0" step="any" value={form.fixed_fees} onChange={set('fixed_fees')} />
            </Field>
          </div>
          <Field label="Foreclosure penalty (%)" htmlFor="foreclosure_penalty_percent" hint={`Blank uses the loan’s ${l.prepayment_penalty_percent}%`}>
            <input id="foreclosure_penalty_percent" type="number" min="0" step="any" value={form.foreclosure_penalty_percent} onChange={set('foreclosure_penalty_percent')} />
          </Field>
          <label className="checkbox">
            <input type="checkbox" checked={form.finance_fees} onChange={set('finance_fees')} /> Add fees to the new loan instead of paying upfront
          </label>
          <ErrorBanner error={error} />
          <button className="btn btn--primary btn--block" type="submit" disabled={busy}>
            {busy ? 'Analysing…' : 'Analyse refinancing'}
          </button>
        </form>

        <div className="stack">
          {busy && <Loading label="Running deterministic comparison and ML assessment…" />}
          {!res && !busy && (
            <div className="card muted">
              The calculation engine compares the full remaining cost of your loan against the new one, including
              processing fees, other charges and any foreclosure penalty. A machine-learning score then ranks how
              promising the opportunity is — it informs, the calculation decides.
            </div>
          )}
          {res && (
            <>
              <section className={`card verdict ${res.worthwhile ? 'verdict--good' : 'verdict--neutral'}`} aria-live="polite">
                <div className="verdict__icon" aria-hidden="true">
                  {res.worthwhile ? '✓' : '–'}
                </div>
                <div>
                  <h2 className="h3">{res.worthwhile ? 'Worth investigating' : 'Probably not worth it'}</h2>
                  <p>{res.recommendation}</p>
                </div>
              </section>

              <section className="stats" aria-label="Refinancing comparison">
                <StatCard label="Rate" value={`${formatPercent(res.current_rate)} → ${formatPercent(res.market_rate)}`} />
                <StatCard label="EMI" value={`${formatINR0(res.current_emi)} → ${formatINR0(res.new_emi)}`} hint={`${formatMonths(res.remaining_months)} → ${formatMonths(res.new_tenure_months)}`} />
                <StatCard label="Net savings" value={formatINR0(res.net_savings)} tone={res.net_savings > 0 ? 'good' : 'bad'} hint="After all fees and penalties" />
                <StatCard label="Breakeven" value={res.breakeven_month ? `${res.breakeven_month} months` : '—'} hint="When savings cover upfront costs" />
              </section>

              <div className="grid grid--2">
                <section className="card" aria-labelledby="cost-h">
                  <h2 id="cost-h" className="h3">
                    Cost breakdown
                  </h2>
                  <table className="table table--compact">
                    <tbody>
                      <tr><th scope="row">Interest on current loan</th><td className="num">{formatINR(res.current_total_interest)}</td></tr>
                      <tr><th scope="row">Interest on new loan</th><td className="num">{formatINR(res.new_total_interest)}</td></tr>
                      <tr><th scope="row">Gross interest saving</th><td className="num">{formatINR(res.gross_interest_saving)}</td></tr>
                      <tr><th scope="row">Processing fee</th><td className="num">− {formatINR(res.processing_fee)}</td></tr>
                      <tr><th scope="row">Other fees</th><td className="num">− {formatINR(res.fixed_fees)}</td></tr>
                      <tr><th scope="row">Foreclosure penalty</th><td className="num">− {formatINR(res.foreclosure_penalty)}</td></tr>
                      {res.financed_costs > 0 && <tr><th scope="row">…of which financed (adds interest)</th><td className="num">{formatINR(res.financed_costs)}</td></tr>}
                      <tr className="row--total"><th scope="row">Net savings</th><td className="num">{formatINR(res.net_savings)}</td></tr>
                    </tbody>
                  </table>
                </section>

                <section className="card" aria-labelledby="ml-h">
                  <h2 id="ml-h" className="h3">
                    ML opportunity assessment
                  </h2>
                  {res.ml.available ? (
                    <>
                      <ScoreMeter score={res.ml.opportunity_score} level={res.ml.opportunity_level} />
                      <p className="small">Confidence: <strong>{res.ml.confidence}</strong> · model {res.ml.model_version} ({res.ml.model_type?.replace('_', ' ')})</p>
                      <h3 className="h4">Primary drivers</h3>
                      <ul className="drivers">
                        {res.ml.drivers.map((d) => (
                          <li key={d.feature}>
                            <span className={`driver__dir driver__dir--${d.direction}`} aria-label={d.direction === 'increases' ? 'raises score' : 'lowers score'}>
                              {d.direction === 'increases' ? '▲' : '▼'}
                            </span>
                            {d.label}
                            {Math.abs(d.impact) >= 0.005 && <span className="muted small"> ({d.impact > 0 ? '+' : ''}{d.impact.toFixed(2)})</span>}
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : (
                    <p className="muted">The ML model is unavailable; the deterministic analysis above is complete on its own.</p>
                  )}
                  <p className="note small">{res.ml.note}</p>
                </section>
              </div>
            </>
          )}
          <PastAnalyses loanId={loanId} key={historyKey} />
        </div>
      </div>
    </>
  );
}
