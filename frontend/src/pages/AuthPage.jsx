import { useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { ErrorBanner, Field } from '../components/ui';
import { useAuth } from '../hooks/useAuth';

export default function AuthPage({ mode = 'login' }) {
  const { user, login, register } = useAuth();
  const nav = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const isLogin = mode === 'login';

  if (user) return <Navigate to={location.state?.from || '/'} replace />;

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await (isLogin ? login(email, password) : register(email, password));
      nav(location.state?.from || '/', { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth">
      <div className="auth__panel card">
        <div className="brand brand--lg">
          <span className="brand__mark" aria-hidden="true">
            <svg viewBox="0 0 32 32" width="24" height="24">
              <path d="M7 22l6-6 4 4 8-10" stroke="currentColor" strokeWidth="3.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </span>
          LoanOptima
        </div>
        <h1>{isLogin ? 'Sign in' : 'Create your account'}</h1>
        <p className="muted">
          Which repayment strategy minimises your total interest while staying affordable? Model it with exact,
          deterministic calculations.
        </p>
        <ErrorBanner error={error} />
        <form onSubmit={submit} noValidate>
          <Field label="Email" htmlFor="email">
            <input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field label="Password" htmlFor="password" hint={isLogin ? null : '8+ characters, mixing letters with digits or symbols'}>
            <input
              id="password"
              type="password"
              autoComplete={isLogin ? 'current-password' : 'new-password'}
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          <button className="btn btn--primary btn--block" type="submit" disabled={busy}>
            {busy ? 'Please wait…' : isLogin ? 'Sign in' : 'Create account'}
          </button>
        </form>
        <p className="muted small center">
          {isLogin ? 'New here? ' : 'Already registered? '}
          <a href={isLogin ? '/register' : '/login'} onClick={(e) => { e.preventDefault(); setError(null); nav(isLogin ? '/register' : '/login'); }}>
            {isLogin ? 'Create an account' : 'Sign in'}
          </a>
        </p>
      </div>
    </div>
  );
}
