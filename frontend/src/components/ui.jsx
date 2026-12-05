import { Link } from 'react-router-dom';

export const DISCLAIMER =
  'LoanOptima provides mathematical simulations and analytical estimates for informational purposes. ' +
  'It does not provide financial advice or guarantee that refinancing or any repayment strategy will be ' +
  'beneficial. Actual loan terms, fees, taxes, lender policies, and market conditions may affect the outcome.';

export function StatCard({ label, value, hint, tone }) {
  return (
    <div className={`stat ${tone ? `stat--${tone}` : ''}`}>
      <div className="stat__label">{label}</div>
      <div className="stat__value">{value}</div>
      {hint && <div className="stat__hint">{hint}</div>}
    </div>
  );
}

export function Loading({ label = 'Loading…' }) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      {label}
    </div>
  );
}

export function ErrorBanner({ error, onRetry }) {
  if (!error) return null;
  return (
    <div className="alert alert--error" role="alert">
      <span aria-hidden="true">⚠</span>
      <div>
        <strong>{error.message || 'Something went wrong'}</strong>
        {error.code && error.code !== 'HTTP_ERROR' && <div className="muted small">Code: {error.code}</div>}
        {error.requestId && <div className="muted small">Request ID: {error.requestId}</div>}
      </div>
      {onRetry && (
        <button type="button" className="btn btn--ghost btn--sm" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, children, action }) {
  return (
    <div className="empty">
      <div className="empty__title">{title}</div>
      {children && <p className="muted">{children}</p>}
      {action}
    </div>
  );
}

export function Field({ label, hint, error, children, htmlFor }) {
  return (
    <div className={`field ${error ? 'field--error' : ''}`}>
      <label htmlFor={htmlFor}>{label}</label>
      {children}
      {error ? (
        <div className="field__error" role="alert">
          {error}
        </div>
      ) : (
        hint && <div className="field__hint">{hint}</div>
      )}
    </div>
  );
}

export function Disclaimer() {
  return (
    <aside className="disclaimer" aria-label="Disclaimer">
      <strong>Not financial advice.</strong> {DISCLAIMER}
    </aside>
  );
}

export function PageHeader({ title, subtitle, back, actions }) {
  return (
    <header className="page-header">
      <div>
        {back && (
          <Link className="back-link" to={back.to}>
            ← {back.label}
          </Link>
        )}
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="page-header__actions">{actions}</div>}
    </header>
  );
}

export function LoanTabs({ loanId, active }) {
  const tabs = [
    ['details', 'Details', `/loans/${loanId}`],
    ['scenarios', 'Scenario builder', `/loans/${loanId}/scenarios`],
    ['optimize', 'Optimization', `/loans/${loanId}/optimize`],
    ['refinance', 'Refinancing', `/loans/${loanId}/refinance`],
  ];
  return (
    <nav className="tabs" aria-label="Loan sections">
      {tabs.map(([key, label, to]) => (
        <Link key={key} to={to} className={`tab ${active === key ? 'tab--active' : ''}`} aria-current={active === key ? 'page' : undefined}>
          {label}
        </Link>
      ))}
    </nav>
  );
}
