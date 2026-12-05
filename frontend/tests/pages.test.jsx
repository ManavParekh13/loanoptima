import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import DashboardPage from '../src/pages/DashboardPage';
import LoanFormPage, { validateLoan } from '../src/pages/LoanFormPage';
import { buildParams } from '../src/pages/ScenarioBuilderPage';
import { AmortizationTable } from '../src/pages/LoanDetailsPage';
import { api } from '../src/services/api';

const LOAN = {
  id: 'l1', name: 'Home loan', loan_type: 'home', principal: 5000000, outstanding_principal: 5000000,
  annual_interest_rate: 8.5, tenure_months: 240, remaining_months: 240, emi: null, start_date: '2026-12-05',
  prepayment_penalty_percent: 0,
  summary: { emi: 43391.16, remaining_interest: 5413878.8, remaining_payment: 10413878.8, months_to_completion: 240, next_payment_date: '2027-01-05', completion_date: '2046-12-05' },
};

const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);

describe('DashboardPage', () => {
  it('shows an empty state with a call to action', async () => {
    vi.spyOn(api, 'listLoans').mockResolvedValue({ items: [], total: 0 });
    wrap(<DashboardPage />);
    expect(await screen.findByText('No loans yet')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add your first loan' })).toHaveAttribute('href', '/loans/new');
  });

  it('shows loans with server-computed EMI and flags refinancing when market rate is lower', async () => {
    vi.spyOn(api, 'listLoans').mockResolvedValue({ items: [LOAN], total: 1 });
    wrap(<DashboardPage />);
    expect(await screen.findByRole('link', { name: 'Home loan' })).toBeInTheDocument();
    expect(screen.getAllByText('₹43,391').length).toBeGreaterThan(0);
    await userEvent.type(screen.getByLabelText(/market interest rate/i), '7.6');
    expect(await screen.findByText(/may benefit from refinancing/i)).toBeInTheDocument();
  });

  it('shows an error banner with retry on failure', async () => {
    const err = Object.assign(new Error('Cannot reach the LoanOptima API'), { code: 'NETWORK_ERROR' });
    vi.spyOn(api, 'listLoans').mockRejectedValue(err);
    wrap(<DashboardPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot reach the LoanOptima API');
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });
});

describe('LoanFormPage', () => {
  it('validates before submitting and does not call the API', async () => {
    const create = vi.spyOn(api, 'createLoan');
    render(
      <MemoryRouter initialEntries={['/loans/new']}>
        <Routes><Route path="/loans/new" element={<LoanFormPage />} /></Routes>
      </MemoryRouter>,
    );
    await userEvent.type(screen.getByLabelText('Annual interest rate (%)'), '-1');
    await userEvent.click(screen.getByRole('button', { name: 'Create loan' }));
    expect(screen.getByText('Interest rate must be greater than or equal to zero')).toBeInTheDocument();
    expect(screen.getByText('Principal must be greater than zero')).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it('validateLoan enforces consistency rules', () => {
    const base = { name: 'x', principal: '100', annual_interest_rate: '8', tenure_months: '12', outstanding_principal: '200', remaining_months: '24', emi: '', start_date: '2026-01-01' };
    const e = validateLoan(base);
    expect(e.outstanding_principal).toMatch(/exceed/);
    expect(e.remaining_months).toMatch(/exceed/);
  });
});

describe('ScenarioBuilder params', () => {
  it('maps form values to typed API parameters', () => {
    expect(buildParams('one_time_prepayment', { amount: '200000', period: '18' })).toEqual({ amount: 200000, period: 18 });
    expect(buildParams('rate_change', { new_rate: '7.5', mode: 'keep_tenure', effective_period: '' })).toEqual({ new_rate: 7.5, mode: 'keep_tenure' });
  });
});

describe('AmortizationTable', () => {
  it('paginates 24 rows at a time', async () => {
    const entries = Array.from({ length: 30 }, (_, i) => ({
      period: i + 1, payment_date: '2027-01-05', opening_balance: 1, emi: 1, interest_component: 1, principal_component: 1,
      prepayment: 0, total_payment: 1, closing_balance: 1, cumulative_interest: 1, cumulative_principal: 1,
    }));
    render(<AmortizationTable entries={entries} />);
    expect(screen.getAllByRole('row')).toHaveLength(25); // header + 24
    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    expect(screen.getAllByRole('row')).toHaveLength(7);
  });
});
