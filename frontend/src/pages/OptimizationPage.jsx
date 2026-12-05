import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ScenarioComparisonChart } from '../charts/LoanCharts';
import { ErrorBanner, Field, Loading, LoanTabs, PageHeader, StatCard } from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { api } from '../services/api';
import { SCENARIO_LABELS, formatINR0, formatMonths } from '../utils/format';

const PREFS = {
  low: 'Maximise savings',
  balanced: 'Balanced',
  high: 'Keep cash free',
};

export default function OptimizationPage() {
  const { loanId } = useParams();
  const loan = useAsync(() => api.getLoan(loanId), [loanId]);
  const [form, setForm] = useState({
    monthly_budget: '10000',
    lump_sum_available: '',
    annual_lump_sum: '',
    market_rate: '',
    refinance_processing_fee_percent: '0.5',
    refinance_fixed_fees: '',
    liquidity_preference: 'balanced',
  });
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [savedId, setSavedId] = useState(null);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  function payload(save = false) {
    const p = { liquidity_preference: form.liquidity_preference, save_recommendation: save };
    for (const k of ['monthly_budget', 'lump_sum_available', 'annual_lump_sum', 'market_rate', 'refinance_processing_fee_percent', 'refinance_fixed_fees']) {
      if (form[k] !== '') p[k] = Number(form[k]);
    }
    return p;
  }

  async function run(e, save = false) {
    e?.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.optimize(loanId, payload(save));
      setResult(r);
      setSavedId(r.saved_scenario_id);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  if (loan.loading) return <Loading />;
  if (loan.error) return <ErrorBanner error={loan.error} onRetry={loan.reload} />;

  const rec = result?.recommended;
  const chartRows = result
    ? result.ranked.slice(0, 8).map((r) => ({ id: r.name, name: r.name, metrics: r.metrics }))
    : [];

  return (
    <>
      <PageHeader title={loan.data.name} subtitle="Optimization — which strategy saves the most while staying affordable?" back={{ to: '/', label: 'Dashboard' }} />
      <LoanTabs loanId={loanId} active="optimize" />

      <div className="grid grid--sidebar">
        <form className="card form" onSubmit={run} noValidate aria-labelledby="opt-h">
          <h2 id="opt-h" className="h3">
            Your constraints
          </h2>
          <Field label="Extra monthly budget (₹)" htmlFor="monthly_budget" hint={`On top of your EMI of ${formatINR0(loan.data.summary.emi)}`}>
            <input id="monthly_budget" type="number" min="0" step="any" inputMode="decimal" value={form.monthly_budget} onChange={set('monthly_budget')} />
          </Field>
          <Field label="Lump sum available now (₹)" htmlFor="lump_sum_available">
            <input id="lump_sum_available" type="number" min="0" step="any" inputMode="decimal" value={form.lump_sum_available} onChange={set('lump_sum_available')} />
          </Field>
          <Field label="Yearly lump sum, e.g. bonus (₹)" htmlFor="annual_lump_sum">
            <input id="annual_lump_sum" type="number" min="0" step="any" inputMode="decimal" value={form.annual_lump_sum} onChange={set('annual_lump_sum')} />
          </Field>
          <Field label="Market rate to consider refinancing (%)" htmlFor="market_rate" hint="Leave blank to skip refinancing">
            <input id="market_rate" type="number" min="0" max="100" step="any" inputMode="decimal" value={form.market_rate} onChange={set('market_rate')} />
          </Field>
          {form.market_rate !== '' && (
            <div className="grid grid--2">
              <Field label="Processing fee (%)" htmlFor="refinance_processing_fee_percent">
                <input id="refinance_processing_fee_percent" type="number" min="0" step="any" value={form.refinance_processing_fee_percent} onChange={set('refinance_processing_fee_percent')} />
              </Field>
              <Field label="Other fees (₹)" htmlFor="refinance_fixed_fees">
                <input id="refinance_fixed_fees" type="number" min="0" step="any" value={form.refinance_fixed_fees} onChange={set('refinance_fixed_fees')} />
              </Field>
            </div>
          )}
          <fieldset className="segmented">
            <legend>Priority</legend>
            <div className="segmented__options">
              {Object.entries(PREFS).map(([k, v]) => (
                <label key={k} className={form.liquidity_preference === k ? 'is-active' : ''}>
                  <input type="radio" name="pref" value={k} checked={form.liquidity_preference === k} onChange={set('liquidity_preference')} />
                  {v}
                </label>
              ))}
            </div>
          </fieldset>
          <ErrorBanner error={error} />
          <button className="btn btn--primary btn--block" type="submit" disabled={busy}>
            {busy ? 'Optimizing…' : 'Find best strategy'}
          </button>
        </form>

        <div className="stack">
          {!result && !busy && (
            <div className="card muted">
              The optimizer generates candidate strategies (prepayments, EMI step-ups, tenure reduction, refinancing),
              drops those that break your budget or cost more than they save, and ranks the rest on net savings,
              months saved and how much cash they leave free. It never picks a strategy on interest alone.
            </div>
          )}
          {busy && <Loading label="Evaluating strategies…" />}
          {rec && (
            <>
              <section className="card recommend" aria-labelledby="rec-h">
                <div className="recommend__eyebrow">Recommended</div>
                <h2 id="rec-h">{rec.name}</h2>
                <p>{result.rationale}</p>
                {rec.comparison && rec.scenario_type !== 'baseline' && (
                  <div className="stats stats--inline">
                    <StatCard label="Net savings" value={formatINR0(rec.comparison.net_savings)} tone="good" />
                    <StatCard label="Interest saved" value={formatINR0(rec.comparison.interest_saved)} />
                    <StatCard label="Months saved" value={rec.comparison.tenure_reduction} />
                    <StatCard label="Monthly cash needed" value={formatINR0(rec.metrics.monthly_cash_requirement)} hint={`${formatINR0(rec.comparison.extra_monthly_cash)} more than today`} />
                  </div>
                )}
                {rec.scenario_type !== 'baseline' &&
                  (savedId ? (
                    <p className="small">
                      ✓ Saved as a scenario. <Link to={`/loans/${loanId}/scenarios`}>Open scenario builder</Link>
                    </p>
                  ) : (
                    <button type="button" className="btn btn--sm" onClick={() => run(null, true)} disabled={busy}>
                      Save as scenario
                    </button>
                  ))}
              </section>

              <section className="card" aria-labelledby="rank-h">
                <h2 id="rank-h" className="h3">
                  Ranked alternatives
                </h2>
                <div className="table-wrap" tabIndex={0} role="region" aria-label="Ranked strategies">
                  <table className="table">
                    <thead>
                      <tr>
                        <th scope="col">#</th>
                        <th scope="col">Strategy</th>
                        <th scope="col" className="num">Score</th>
                        <th scope="col" className="num">Net savings</th>
                        <th scope="col" className="num">Months saved</th>
                        <th scope="col" className="num">Extra / month</th>
                        <th scope="col" className="num">Total interest</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.ranked.map((r) => (
                        <tr key={r.name} className={r.rank === 1 ? 'row--best' : ''}>
                          <td>{r.rank}</td>
                          <th scope="row">
                            {r.name}
                            <div className="muted small">{SCENARIO_LABELS[r.scenario_type]}</div>
                          </th>
                          <td className="num">{r.score.toFixed(3)}</td>
                          <td className="num">{formatINR0(r.comparison.net_savings)}</td>
                          <td className="num">{r.comparison.tenure_reduction}</td>
                          <td className="num">{formatINR0(Math.max(r.comparison.extra_monthly_cash, 0))}</td>
                          <td className="num">{formatINR0(r.metrics.total_interest)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="muted small">
                  Weights — net savings {result.weights.net_savings}, months saved {result.weights.tenure_reduction}, cash headroom {result.weights.liquidity}.
                </p>
              </section>

              {result.infeasible.length > 0 && (
                <section className="card" aria-labelledby="inf-h">
                  <h2 id="inf-h" className="h3">
                    Ruled out
                  </h2>
                  <ul className="plain-list">
                    {result.infeasible.map((r) => (
                      <li key={r.name}>
                        <strong>{r.name}</strong> — <span className="muted">{r.reasons.join('; ')}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <div className="stack charts">
                <ScenarioComparisonChart rows={chartRows} measure="interest" highlight={rec.name} />
                <ScenarioComparisonChart rows={chartRows} measure="months" highlight={rec.name} />
              </div>
              <p className="muted small">Baseline completes in {formatMonths(result.baseline.months_to_completion)}.</p>
            </>
          )}
        </div>
      </div>
    </>
  );
}
