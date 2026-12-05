import { describe, expect, it, vi } from 'vitest';
import { ApiError, api, request, setUnauthorizedHandler, tokenStore } from '../src/services/api';

function mockFetch(status, body, headers = {}) {
  return vi.spyOn(globalThis, 'fetch').mockResolvedValue({
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (k) => headers[k] ?? null },
    json: async () => body,
  });
}

describe('api client', () => {
  it('sends bearer token and JSON body', async () => {
    tokenStore.set('tok123');
    const f = mockFetch(201, { id: 'x' });
    await api.createLoan({ name: 'A' });
    const [url, opts] = f.mock.calls[0];
    expect(url).toBe('/api/v1/loans');
    expect(opts.method).toBe('POST');
    expect(opts.headers.Authorization).toBe('Bearer tok123');
    expect(JSON.parse(opts.body)).toEqual({ name: 'A' });
  });

  it('normalises the structured error contract', async () => {
    mockFetch(400, { error: { code: 'INVALID_LOAN_PARAMETER', message: 'Interest rate must be greater than or equal to zero', request_id: 'r1', field: 'annual_interest_rate' } });
    const err = await request('POST', '/loans', {}).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(400);
    expect(err.code).toBe('INVALID_LOAN_PARAMETER');
    expect(err.requestId).toBe('r1');
    expect(err.field).toBe('annual_interest_rate');
  });

  it('calls the unauthorized handler on 401', async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    mockFetch(401, { error: { code: 'INVALID_TOKEN', message: 'Invalid or expired token', request_id: 'r2' } });
    await expect(api.listLoans()).rejects.toThrow('Invalid or expired token');
    expect(handler).toHaveBeenCalledOnce();
  });

  it('maps network failures to NETWORK_ERROR', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));
    const err = await api.getLoan('x').catch((e) => e);
    expect(err.code).toBe('NETWORK_ERROR');
  });

  it('returns null for 204', async () => {
    mockFetch(204, null);
    expect(await api.deleteLoan('x')).toBeNull();
  });

  it('refreshes once on 401, retries, and stores the rotated pair', async () => {
    tokenStore.setPair({ access_token: 'old-access', refresh_token: 'refresh-1' });
    const reply = (status, body) => ({ ok: status < 300, status, headers: { get: () => null }, json: async () => body });
    const f = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(reply(401, { error: { code: 'INVALID_TOKEN', message: 'expired' } }))
      .mockResolvedValueOnce(reply(200, { access_token: 'new-access', refresh_token: 'refresh-2' }))
      .mockResolvedValueOnce(reply(200, { items: [], total: 0 }));
    expect(await api.listLoans()).toEqual({ items: [], total: 0 });
    expect(f.mock.calls[1][0]).toBe('/api/v1/auth/refresh');
    expect(JSON.parse(f.mock.calls[1][1].body)).toEqual({ refresh_token: 'refresh-1' });
    expect(f.mock.calls[2][1].headers.Authorization).toBe('Bearer new-access');
    expect(tokenStore.getRefresh()).toBe('refresh-2');
  });

  it('concurrent 401s share a single refresh exchange', async () => {
    tokenStore.setPair({ access_token: 'old', refresh_token: 'r1' });
    const reply = (status, body) => ({ ok: status < 300, status, headers: { get: () => null }, json: async () => body });
    const f = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, opts) => {
      if (url.endsWith('/auth/refresh')) return reply(200, { access_token: 'new', refresh_token: 'r2' });
      return opts.headers.Authorization === 'Bearer new' ? reply(200, { ok: true }) : reply(401, { error: { code: 'INVALID_TOKEN', message: 'x' } });
    });
    await Promise.all([api.getLoan('a'), api.getLoan('b'), api.getLoan('c')]);
    expect(f.mock.calls.filter(([url]) => url.endsWith('/auth/refresh'))).toHaveLength(1);
  });

  it('signs out when the refresh token is rejected', async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    tokenStore.setPair({ access_token: 'old', refresh_token: 'spent' });
    const reply = (status) => ({ ok: false, status, headers: { get: () => null }, json: async () => ({ error: { code: 'INVALID_REFRESH_TOKEN', message: 'Session expired' } }) });
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => reply(401));
    await expect(api.listLoans()).rejects.toThrow();
    expect(handler).toHaveBeenCalledOnce();
  });
});
