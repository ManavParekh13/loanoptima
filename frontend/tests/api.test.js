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
});
