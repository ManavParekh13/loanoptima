import { useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { InterestPrincipalChart, PrincipalTrajectoryChart } from '../charts/LoanCharts';
import { ErrorBanner, Loading, LoanTabs, PageHeader, StatCard } from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { api } from '../services/api';
import { LOAN_TYPES, formatDate, formatINR, formatINR0, formatMonths, formatPercent, perInstallment, structureLabel } from '../utils/format';

const PAGE = 24;

export function AmortizationTable({ entries }) {
  const [page, setPage] = useState(0);
  const pages = Math.ceil(entries.length / PAGE);
  const rows = entries.slice(page * PAGE, page * PAGE + PAGE);
  return (
    <section className="card" aria-labelledby="amort-h">
      <div className="card__head">
        <h2 id="amort-h" className="h3">
          Amortization schedule
        </h2>
        <span className="muted small">
          {entries.length} installments · values rounded half-up to the paisa
        </span>
      </div>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Amortization schedule table">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Date</th>
              <th scope="col" className="num">Opening</th>
              <th scope="col" className="num">EMI</th>
              <th scope="col" className="num">Interest</th>
              <th scope="col" className="num">Principal</th>
              <th scope="col" className="num">Prepayment</th>
              <th scope="col" className="num">Total paid</th>
              <th scope="col" className="num">Closing</th>
              <th scope="col" className="num">Cum. interest</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.period}>
                <td>{r.period}</td>
                <td className="nowrap">{formatDate(r.payment_date)}</td>
                <td className="num">{formatINR(r.opening_balance)}</td>
                <td className="num">{formatINR(r.emi)}</td>
                <td className="num">{formatINR(r.interest_component)}</td>
                <td className="num">{formatINR(r.principal_component)}</td>
                <td className="num">{r.prepayment ? formatINR(r.prepayment) : '—'}</td>
                <td className="num">{formatINR(r.total_payment)}</td>
                <td className="num">{formatINR(r.closing_balance)}</td>
                <td className="num">{formatINR(r.cumulative_interest)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="pager" role="navigation" aria-label="Schedule pages">
          <button type="button" className="btn btn--ghost btn--sm" disabled={page === 0} onClick={() => setPage(0)}>
            « First
          </button>
          <button type="button" className="btn btn--ghost btn--sm" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>
            ‹ Prev
          </button>
          <span className="small">
            Installments {page * PAGE + 1}–{Math.min(page * PAGE + PAGE, entries.length)} · page {page + 1} of {pages}
          </span>
          <button type="button" className="btn btn--ghost btn--sm" disabled={page >= pages - 1} onClick={() => setPage((p) => p + 1)}>
            Next ›
          </button>
          <button type="button" className="btn btn--ghost btn--sm" disabled={page >= pages - 1} onClick={() => setPage(pages - 1)}>
            Last »
          </button>
        </div>
      )}
    </section>
  );
}

export default function LoanDetailsPage() {
  const { loanId } = useParams();
  const nav = useNavigate();
  const loan = useAsync(() => api.getLoan(loanId), [loanId]);
  const sched = useAsync(() => api.amortization(loanId), [loanId]);
  const [deleting, setDeleting] = useState(false);
  const [delError, setDelError] = useState(null);

  const entries = useMemo(() => sched.data?.entries || [], [sched.data]);

  async function remove() {
    if (!window.confirm('Delete this loan and all its scenarios? This cannot be undone.')) return;
    setDeleting(true);
    try {
      await api.deleteLoan(loanId);
      nav('/');
    } catch (e) {
      setDelError(e);
      setDeleting(false);
    }
  }

  if (loan.loading) return <Loading />;
  if (loan.error) return <ErrorBanner error={loan.error} onRetry={loan.reload} />;
  const l = loan.data;
  const m = sched.data?.metrics;

  return (
    <>
      <PageHeader
        title={l.name}
        subtitle={`${LOAN_TYPES[l.loan_type] || l.loan_type} loan · ${formatPercent(l.annual_interest_rate)} · started ${formatDate(l.start_date)}`}
        back={{ to: '/', label: 'Dashboard' }}
        actions={
          <>
            <Link className="btn btn--ghost" to={`/loans/${loanId}/edit`}>
              Edit
            </Link>
            <button type="button" className="btn btn--danger" onClick={remove} disabled={deleting}>
              {deleting ? 'Deleting…' : 'Delete'}
            </button>
          </>
        }
      />
      <LoanTabs loanId={loanId} active="details" />
      <ErrorBanner error={delError} />

      <section className="stats" aria-label="Loan summary">
        <StatCard
          label={`EMI ${perInstallment(l.summary.installment_months)}`}
          value={formatINR(l.summary.current_installment)}
          hint={
            l.summary.current_installment !== l.summary.emi
              ? `Interest only now; ${formatINR0(l.summary.emi)} afterwards`
              : `${structureLabel(l)} · ${l.emi ? 'contractual' : 'computed by the engine'}`
          }
        />
        <StatCard label="Outstanding principal" value={formatINR0(l.outstanding_principal)} hint={`of ${formatINR0(l.principal)} borrowed`} />
        <StatCard label="Remaining interest" value={formatINR0(l.summary.remaining_interest)} />
        <StatCard
          label="Remaining tenure"
          value={formatMonths(l.summary.months_to_completion)}
          hint={`Next EMI ${formatDate(l.summary.next_payment_date)} · ends ${formatDate(l.summary.completion_date)}`}
        />
      </section>

      {sched.loading && <Loading label="Building amortization schedule…" />}
      <ErrorBanner error={sched.error} onRetry={sched.reload} />
      {m && (
        <>
          <div className="grid grid--2 charts">
            <PrincipalTrajectoryChart entries={entries} installmentMonths={l.summary.installment_months} />
            <InterestPrincipalChart entries={entries} installmentMonths={l.summary.installment_months} />
          </div>
          <p className="muted small">
            Total payable from today: <strong>{formatINR(m.total_payment)}</strong> ({formatINR(m.total_principal)} principal +{' '}
            {formatINR(m.total_interest)} interest).
          </p>
          <AmortizationTable entries={entries} />
        </>
      )}
    </>
  );
}
