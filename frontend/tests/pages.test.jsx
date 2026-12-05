import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import DashboardPage from '../src/pages/DashboardPage';
import LoanFormPage, { toPayload, validateLoan } from '../src/pages/LoanFormPage';
import { buildParams } from '../src/pages/ScenarioBuilderPage';
import { AmortizationTable } from '../src/pages/LoanDetailsPage';
import { api } from '../src/services/api';

const LOAN = {
  id: 'l1', name: 'Home loan', loan_type: 'home', principal: 5000000, outstanding_principal: 5000000,
  annual_interest_rate: 8.5, tenure_months: 240, remaining_months: 240, emi: null, start_date: '2026-12-05',
  prepayment_penalty_percent: 0,
  emi_frequency: 'monthly', rate_type: 'fixed', rate_resets: [], reset_policy: 'keep_emi', repayment_type: 'amortizing', step_up_percent: 0, interest_only_months: 0,
  summary: { emi: 43391.16, current_installment: 43391.16, installment_months: 1, remaining_interest: 5413878.8, remaining_payment: 10413878.8, months_to_completion: 240, next_payment_date: '2027-01-05', completion_date: '2046-12-05' },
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

  it('shows structure fields only when they apply and sends them typed', async () => {
    const create = vi.spyOn(api, 'createLoan').mockResolvedValue({ id: 'n1' });
    render(
      <MemoryRouter initialEntries={['/loans/new']}>
        <Routes>
          <Route path="/loans/new" element={<LoanFormPage />} />
          <Route path="/loans/:id" element={<p>saved</p>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.queryByLabelText('Yearly step-up (%)')).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Loan name'), 'Floating');
    await userEvent.type(screen.getByLabelText('Principal (₹)'), '3000000');
    await userEvent.type(screen.getByLabelText('Annual interest rate (%)'), '9');
    await userEvent.type(screen.getByLabelText('Tenure (months)'), '180');
    await userEvent.selectOptions(screen.getByLabelText('Installment frequency'), 'quarterly');
    await userEvent.selectOptions(screen.getByLabelText('Repayment'), 'step_up');
    await userEvent.type(screen.getByLabelText('Yearly step-up (%)'), '3');
    await userEvent.selectOptions(screen.getByLabelText('Interest rate type'), 'floating');
    await userEvent.click(screen.getByRole('button', { name: '+ Add rate reset' }));
    const reset = screen.getByRole('group', { name: 'Rate reset 1' });
    await userEvent.type(within(reset).getByLabelText('Effective from'), '2028-04-01');
    await userEvent.type(within(reset).getByLabelText('New rate (%)'), '9.75');
    await userEvent.click(screen.getByRole('button', { name: 'Create loan' }));
    expect(create.mock.calls[0][0]).toMatchObject({
      emi_frequency: 'quarterly', repayment_type: 'step_up', step_up_percent: 3, interest_only_months: 0,
      rate_type: 'floating', reset_policy: 'keep_emi', rate_resets: [{ effective_date: '2028-04-01', annual_interest_rate: 9.75 }],
    });
    expect(await screen.findByText('saved')).toBeInTheDocument();
  });

  it('validates structure rules', () => {
    const base = { name: 'x', principal: '100', annual_interest_rate: '8', tenure_months: '61', outstanding_principal: '', remaining_months: '', emi: '', start_date: '2026-01-01', emi_frequency: 'quarterly', repayment_type: 'interest_only', interest_only_months: '61', step_up_percent: '', rate_type: 'floating', reset_policy: 'keep_emi', rate_resets: [{ effective_date: '2027-01-01', annual_interest_rate: '9' }, { effective_date: '2027-01-01', annual_interest_rate: '9.5' }] };
    const e = validateLoan(base);
    expect(e.tenure_months).toMatch(/multiples of 3/);
    expect(e.interest_only_months).toMatch(/shorter than the tenure/);
    expect(e.reset_1).toMatch(/share this date/);
    expect(validateLoan({ ...base, tenure_months: '60', repayment_type: 'step_up', step_up_percent: '80', rate_resets: [] }).step_up_percent).toMatch(/between 0 and 50/);
  });

  it('drops structure values that do not apply to the chosen type', () => {
    const p = toPayload({ name: 'x', principal: '1', annual_interest_rate: '8', tenure_months: '12', outstanding_principal: '', remaining_months: '', emi: '', start_date: '2026-01-01', loan_type: 'home', prepayment_penalty_percent: '0', property_value: '', emi_frequency: 'monthly', repayment_type: 'amortizing', step_up_percent: '4', interest_only_months: '6', rate_type: 'fixed', reset_policy: 'keep_emi', rate_resets: [{ effective_date: '2027-01-01', annual_interest_rate: '9' }] }, false);
    expect(p).toMatchObject({ step_up_percent: 0, interest_only_months: 0, rate_resets: [] });
  });

  it('validateLoan enforces consistency rules', () => {
    const base = { name: 'x', principal: '100', annual_interest_rate: '8', tenure_months: '12', outstanding_principal: '200', remaining_months: '24', emi: '', start_date: '2026-01-01', emi_frequency: 'monthly', repayment_type: 'amortizing', rate_type: 'fixed', rate_resets: [] };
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
