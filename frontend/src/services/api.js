/**
 * Thin client for the LoanOptima API. The backend is authoritative for every
 * financial number - this module only moves JSON and normalises errors.
 */

const BASE = import.meta.env.VITE_API_BASE || '/api/v1';
const TOKEN_KEY = 'loanoptima.token';
const REFRESH_KEY = 'loanoptima.refresh';

export class ApiError extends Error {
  constructor(status, code, message, requestId, field) {
    super(message);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.field = field;
  }
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

/**
 * Access tokens live 15 minutes; the refresh token (14 days, single use) gets a
 * new pair. Both sit in localStorage: the strict CSP (no inline or third-party
 * script) is what keeps them out of reach of injected code.
 */
export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  getRefresh: () => localStorage.getItem(REFRESH_KEY),
  set: (t) => localStorage.setItem(TOKEN_KEY, t),
  setPair: ({ access_token, refresh_token }) => {
    localStorage.setItem(TOKEN_KEY, access_token);
    if (refresh_token) localStorage.setItem(REFRESH_KEY, refresh_token);
  },
  clear: () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
};

// One refresh at a time: concurrent 401s wait for the same exchange, because a
// refresh token can only be spent once (re-use revokes the whole session).
let refreshing = null;
async function refreshSession() {
  if (!refreshing) {
    const refreshToken = tokenStore.getRefresh();
    refreshing = (async () => {
      if (!refreshToken) return false;
      try {
        const res = await fetch(`${BASE}/auth/refresh`, {
          method: 'POST',
          headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!res.ok) return false;
        tokenStore.setPair(await res.json());
        return true;
      } catch {
        return false;
      }
    })().finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

export async function parseError(res) {
  let body = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON error */
  }
  const err = body && body.error;
  return new ApiError(
    res.status,
    err?.code || 'HTTP_ERROR',
    err?.message || `Request failed (${res.status})`,
    err?.request_id || res.headers.get('X-Request-ID'),
    err?.field,
  );
}

export async function request(method, path, body, { auth = true, retried = false } = {}) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const token = tokenStore.get();
  if (auth && token) headers.Authorization = `Bearer ${token}`;
  const refreshAtStart = tokenStore.getRefresh();

  let res;
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'NETWORK_ERROR', 'Cannot reach the LoanOptima API. Is the backend running?');
  }
  if (res.status === 204) return null;
  if (!res.ok) {
    const err = await parseError(res);
    if (res.status === 401 && auth) {
      if (!retried && refreshAtStart) {
        // Another tab may already have rotated the pair; otherwise exchange it now.
        const renewed = tokenStore.getRefresh() !== refreshAtStart || (await refreshSession());
        if (renewed) return request(method, path, body, { auth, retried: true });
      }
      onUnauthorized();
    }
    throw err;
  }
  return res.json();
}

export const api = {
  register: (email, password) => request('POST', '/auth/register', { email, password }, { auth: false }),
  login: (email, password) => request('POST', '/auth/login', { email, password }, { auth: false }),
  me: () => request('GET', '/auth/me'),
  logout: (refreshToken) => request('POST', '/auth/logout', { refresh_token: refreshToken }, { auth: false }),

  listLoans: (limit = 100, offset = 0) => request('GET', `/loans?limit=${limit}&offset=${offset}`),
  getLoan: (id) => request('GET', `/loans/${id}`),
  createLoan: (data) => request('POST', '/loans', data),
  updateLoan: (id, data) => request('PUT', `/loans/${id}`, data),
  deleteLoan: (id) => request('DELETE', `/loans/${id}`),
  calculate: (id) => request('POST', `/loans/${id}/calculate`),
  amortization: (id) => request('GET', `/loans/${id}/amortization`),

  listScenarios: (loanId) => request('GET', `/loans/${loanId}/scenarios`),
  createScenario: (loanId, data) => request('POST', `/loans/${loanId}/scenarios`, data),
  getScenario: (id) => request('GET', `/scenarios/${id}`),
  deleteScenario: (id) => request('DELETE', `/scenarios/${id}`),

  optimize: (loanId, data) => request('POST', `/loans/${loanId}/optimize`, data),
  refinance: (loanId, data) => request('POST', `/loans/${loanId}/refinancing-analysis`, data),
  pastAnalyses: (loanId) => request('GET', `/loans/${loanId}/refinancing-analyses`),
  recordOutcome: (predictionId, data) => request('PUT', `/refinancing-analyses/${predictionId}/outcome`, data),
};
