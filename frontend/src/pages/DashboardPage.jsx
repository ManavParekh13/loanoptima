import { useState } from 'react';
import { Link } from 'react-router-dom';
import { EmptyState, ErrorBanner, Loading, PageHeader, StatCard } from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { api } from '../services/api';
import { LOAN_TYPES, formatDate, formatINR0, formatMonths, formatPercent, perInstallment } from '../utils/format';

const MARKET_KEY = 'loanoptima.marketRate';
const ALERT_GAP = 0.5; // percentage points: a display threshold for "worth checking", not a calculation

export default function DashboardPage() {
  const { data, error, loading, reload } = useAsync(() => api.listLoans(), []);
  const [market, setMarket] = useState(() => localStorage.getItem(MARKET_KEY) || '');

  function updateMarket(v) {
    setMarket(v);
    if (v) localStorage.setItem(MARKET_KEY, v);
    else localStorage.removeItem(MARKET_KEY);
  }

  if (loading) return <Loading label="Loading your loans…" />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;

  const loans = data.items;
  // Portfolio totals are sums of server-computed, already-rounded figures (display aggregation only).
  const totals = loans.reduce(
    (acc, l) => ({
      outstanding: acc.outstanding + l.outstanding_principal,
      // Quarterly/yearly installments count as their monthly equivalent.
      emi: acc.emi + (l.summary ? l.summary.current_installment / l.summary.installment_months : 0),
      interest: acc.interest + (l.summary?.remaining_interest || 0),
    }),
    { outstanding: 0, emi: 0, interest: 0 },
  );
  const marketRate = market === '' ? null : Number(market);
  const alerts = marketRate === null ? [] : loans.filter((l) => l.annual_interest_rate - marketRate >= ALERT_GAP);

  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle="Your active loans at a glance"
        actions={
          <Link to="/loans/new" className="btn btn--primary">
            + Add loan
          </Link>
        }
      />

      {loans.length === 0 ? (
        <EmptyState
          title="No loans yet"
          action={
            <Link to="/loans/new" className="btn btn--primary">
              Add your first loan
            </Link>
          }
        >
          Add a loan to see its EMI, full amortization schedule, prepayment scenarios and refinancing opportunities.
        </EmptyState>
      ) : (
        <>
          <section className="stats" aria-label="Portfolio summary">
            <StatCard label="Active loans" value={loans.length} />
            <StatCard label="Outstanding principal" value={formatINR0(totals.outstanding)} />
            <StatCard label="Monthly EMI" value={formatINR0(totals.emi)} hint="Non-monthly installments as a monthly equivalent" />
            <StatCard label="Remaining interest" value={formatINR0(totals.interest)} hint="If you follow current schedules" />
          </section>

          <section className="card market-card" aria-labelledby="market-h">
            <div>
              <h2 id="market-h" className="h3">
                Refinancing alerts
              </h2>
              <p className="muted small">
                Enter the rate lenders are offering today. Loans charging {ALERT_GAP}%+ more are flagged for a full
                refinancing analysis (fees and net savings are computed by the engine on the loan’s page).
              </p>
            </div>
            <label className="inline-field">
              <span>Market rate</span>
              <input
                type="number"
                step="0.01"
                min="0"
                max="100"
                inputMode="decimal"
                placeholder="e.g. 7.6"
                value={market}
                onChange={(e) => updateMarket(e.target.value)}
                aria-label="Current market interest rate in percent"
              />
              <span className="muted">%</span>
            </label>
          </section>
          {alerts.length > 0 && (
            <div className="alert alert--info" role="status">
              <span aria-hidden="true">ℹ</span>
              <div>
                <strong>
                  {alerts.length} loan{alerts.length > 1 ? 's' : ''} may benefit from refinancing:
                </strong>{' '}
                {alerts.map((l, i) => (
                  <span key={l.id}>
                    {i > 0 && ', '}
                    <Link to={`/loans/${l.id}/refinance?market=${marketRate}`}>
                      {l.name} ({formatPercent(l.annual_interest_rate)} → {formatPercent(marketRate)})
                    </Link>
                  </span>
                ))}
              </div>
            </div>
          )}

          <section className="loan-grid" aria-label="Loans">
            {loans.map((l) => (
              <article key={l.id} className="card loan-card">
                <header className="loan-card__head">
                  <div>
                    <h2 className="h3">
                      <Link to={`/loans/${l.id}`}>{l.name}</Link>
                    </h2>
                    <span className="badge">{LOAN_TYPES[l.loan_type] || l.loan_type}</span>
                    {alerts.includes(l) && <span className="badge badge--info">Refinance check</span>}
                  </div>
                  <div className="rate">{formatPercent(l.annual_interest_rate)}</div>
                </header>
                <dl className="kv">
                  <div>
                    <dt>Outstanding</dt>
                    <dd>{formatINR0(l.outstanding_principal)}</dd>
                  </div>
                  <div>
                    <dt>EMI {l.summary && l.summary.installment_months > 1 ? perInstallment(l.summary.installment_months) : ''}</dt>
                    <dd>{formatINR0(l.summary?.current_installment)}</dd>
                  </div>
                  <div>
                    <dt>Remaining interest</dt>
                    <dd>{formatINR0(l.summary?.remaining_interest)}</dd>
                  </div>
                  <div>
                    <dt>Time left</dt>
                    <dd>{formatMonths(l.summary?.months_to_completion)}</dd>
                  </div>
                </dl>
                <footer className="loan-card__foot">
                  <span className="muted small">Next EMI {formatDate(l.summary?.next_payment_date)}</span>
                  <div className="btn-row">
                    <Link className="btn btn--ghost btn--sm" to={`/loans/${l.id}/scenarios`}>
                      Scenarios
                    </Link>
                    <Link className="btn btn--sm" to={`/loans/${l.id}/optimize`}>
                      Find savings
                    </Link>
                  </div>
                </footer>
              </article>
            ))}
          </section>
        </>
      )}
    </>
  );
}
