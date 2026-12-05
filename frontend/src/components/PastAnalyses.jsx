import { useState } from 'react';
import { useAsync } from '../hooks/useAsync';
import { api } from '../services/api';
import { formatDate, formatINR0, formatPercent } from '../utils/format';
import { ErrorBanner, Field } from './ui';

/**
 * Earlier refinancing analyses for a loan, each with "what actually happened".
 * Refinanced outcomes with a realized saving become real training examples for the ML model.
 */
export default function PastAnalyses({ loanId }) {
  const list = useAsync(() => api.pastAnalyses(loanId), [loanId]);
  const [open, setOpen] = useState(null);
  if (list.loading || list.error || !list.data?.length) return null;
  return (
    <section className="card" aria-labelledby="past-h">
      <h2 id="past-h" className="h3">
        Past analyses
      </h2>
      <p className="muted small">
        If you refinanced, record what you actually saved. These real outcomes are what the opportunity model can later be retrained on.
      </p>
      <ul className="plain-list past">
        {list.data.map((a) => (
          <li key={a.prediction_id} className="past__item">
            <div className="past__row">
              <span>
                {formatDate(a.created_at.slice(0, 10))} · {formatPercent(a.current_rate)} → {formatPercent(a.market_rate)} · net {formatINR0(a.net_savings)}
              </span>
              <span className="small">
                {a.outcome ? <OutcomeSummary outcome={a.outcome} /> : <span className="muted">No outcome yet</span>}{' '}
                <button type="button" className="btn btn--sm btn--ghost" aria-expanded={open === a.prediction_id} onClick={() => setOpen(open === a.prediction_id ? null : a.prediction_id)}>
                  {a.outcome ? 'Edit outcome' : 'Record outcome'}
                </button>
              </span>
            </div>
            {open === a.prediction_id && (
              <OutcomeForm
                analysis={a}
                onSaved={() => {
                  setOpen(null);
                  list.reload();
                }}
              />
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function OutcomeSummary({ outcome }) {
  if (!outcome.refinanced) return <span className="muted">Did not refinance</span>;
  return (
    <span>
      Refinanced · saved {formatINR0(outcome.realized_net_savings)}
      {outcome.worthwhile !== null && <span className={`badge badge--${outcome.worthwhile ? 'high' : 'low'}`}>{outcome.worthwhile ? 'Worthwhile' : 'Below threshold'}</span>}
    </span>
  );
}

export function OutcomeForm({ analysis, onSaved }) {
  const o = analysis.outcome;
  const id = analysis.prediction_id;
  const [refinanced, setRefinanced] = useState(o ? String(o.refinanced) : 'true');
  const [saving, setSaving] = useState(o?.realized_net_savings != null ? String(o.realized_net_savings) : '');
  const [when, setWhen] = useState(o?.refinanced_on || '');
  const [notes, setNotes] = useState(o?.notes || '');
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    const did = refinanced === 'true';
    if (did && saving === '') {
      setError({ message: 'Enter the net saving you actually realized (negative if it cost you)' });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.recordOutcome(id, {
        refinanced: did,
        realized_net_savings: did ? Number(saving) : null,
        refinanced_on: did && when ? when : null,
        notes: notes.trim() || null,
      });
      onSaved();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form past__form" onSubmit={submit} noValidate aria-label="Record outcome">
      <div className="grid grid--2">
        <Field label="Did you refinance?" htmlFor={`refi-${id}`}>
          <select id={`refi-${id}`} value={refinanced} onChange={(e) => setRefinanced(e.target.value)}>
            <option value="true">Yes</option>
            <option value="false">No</option>
          </select>
        </Field>
        {refinanced === 'true' && (
          <>
            <Field label="Net saving realized (₹)" htmlFor={`saving-${id}`} hint="After all fees and penalties">
              <input id={`saving-${id}`} type="number" step="any" inputMode="decimal" value={saving} onChange={(e) => setSaving(e.target.value)} />
            </Field>
            <Field label="Refinanced on" htmlFor={`when-${id}`}>
              <input id={`when-${id}`} type="date" value={when} onChange={(e) => setWhen(e.target.value)} />
            </Field>
          </>
        )}
        <Field label="Notes (optional)" htmlFor={`notes-${id}`}>
          <input id={`notes-${id}`} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      <ErrorBanner error={error} />
      <button type="submit" className="btn btn--sm btn--primary" disabled={busy}>
        {busy ? 'Saving…' : 'Save outcome'}
      </button>
    </form>
  );
}
