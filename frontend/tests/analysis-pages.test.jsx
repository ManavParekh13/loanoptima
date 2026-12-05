import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import OptimizationPage from '../src/pages/OptimizationPage';
import RefinancingPage from '../src/pages/RefinancingPage';
import { api } from '../src/services/api';

const LOAN = {
  id: 'l1', name: 'Home loan', loan_type: 'home', principal: 5000000, outstanding_principal: 5000000,
  annual_interest_rate: 8.5, tenure_months: 240, remaining_months: 240, emi: null, start_date: '2026-12-05',
  prepayment_penalty_percent: 1,
  emi_frequency: 'monthly', rate_type: 'fixed', rate_resets: [], reset_policy: 'keep_emi', repayment_type: 'amortizing', step_up_percent: 0, interest_only_months: 0,
  summary: { emi: 43391.16, current_installment: 43391.16, installment_months: 1, remaining_interest: 5413878.8, remaining_payment: 10413878.8, months_to_completion: 240, next_payment_date: '2027-01-05', completion_date: '2046-12-05' },
};

const metrics = (interest, months, monthly = 43391.16) => ({
  emi: 43391.16, total_interest: interest, total_payment: 5000000 + interest, months_to_completion: months,
  monthly_cash_requirement: monthly, total_cash_outflow: 5000000 + interest,
});
const comparison = (net, months, extra = 0) => ({ net_savings: net, interest_saved: net, tenure_reduction: months, extra_monthly_cash: extra });

const OPTIMIZE = {
  baseline: metrics(5413878.8, 240),
  recommended: {
    name: 'Monthly prepayment 10000', scenario_type: 'monthly_prepayment', rank: 1, score: 0.812,
    metrics: metrics(3600000, 170, 53391.16), comparison: comparison(1813878.8, 70, 10000),
  },
  ranked: [
    { name: 'Monthly prepayment 10000', scenario_type: 'monthly_prepayment', rank: 1, score: 0.812, metrics: metrics(3600000, 170, 53391.16), comparison: comparison(1813878.8, 70, 10000) },
    { name: 'EMI +10%', scenario_type: 'emi_increase', rank: 2, score: 0.65, metrics: metrics(4300000, 190), comparison: comparison(1113878.8, 50, 4339.12) },
    { name: 'Baseline', scenario_type: 'baseline', rank: 3, score: 0.3, metrics: metrics(5413878.8, 240), comparison: comparison(0, 0) },
  ],
  infeasible: [{ name: 'EMI +20%', scenario_type: 'emi_increase', reasons: ['Needs 8678 extra per month; budget is 5000'] }],
  weights: { net_savings: 0.5, tenure_reduction: 0.2, liquidity: 0.3 },
  rationale: 'Saves the most after penalties while staying inside your monthly budget.',
  saved_scenario_id: null,
};

const REFI = {
  current_rate: 8.5, market_rate: 7.25, current_emi: 43391.16, new_emi: 39519.6, remaining_months: 240, new_tenure_months: 240,
  current_total_interest: 5413878.8, new_total_interest: 4484704, gross_interest_saving: 929174.8,
  processing_fee: 25000, fixed_fees: 10000, foreclosure_penalty: 50000, financed_costs: 0, net_savings: 844174.8,
  breakeven_month: 23, worthwhile: true, recommendation: 'Refinancing saves ₹8,44,175 after all costs.',
  ml: {
    available: true, opportunity_score: 0.83, opportunity_level: 'HIGH', confidence: 'high', model_version: 'refinance-v1',
    model_type: 'logistic_regression', note: 'Model trained on SYNTHETIC data.',
    drivers: [
      { feature: 'rate_differential', label: 'Rate gap of 1.25 points', direction: 'increases', impact: 0.31 },
      { feature: 'upfront_cost_ratio', label: 'Upfront costs', direction: 'decreases', impact: -0.08 },
    ],
  },
};

function renderAt(path, element, pattern) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path={pattern} element={element} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('OptimizationPage', () => {
  it('sends typed constraints and shows the recommendation, ranking and ruled-out strategies', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    const optimize = vi.spyOn(api, 'optimize').mockResolvedValue(OPTIMIZE);
    renderAt('/loans/l1/optimize', <OptimizationPage />, '/loans/:loanId/optimize');

    const lump = await screen.findByLabelText('Lump sum available now (₹)');
    await userEvent.type(lump, '200000');
    await userEvent.click(screen.getByLabelText('Keep cash free'));
    await userEvent.click(screen.getByRole('button', { name: 'Find best strategy' }));

    expect(optimize).toHaveBeenCalledWith('l1', {
      liquidity_preference: 'high', save_recommendation: false, monthly_budget: 10000, lump_sum_available: 200000,
      refinance_processing_fee_percent: 0.5,
    });
    const rec = await screen.findByRole('region', { name: 'Monthly prepayment 10000' });
    expect(within(rec).getAllByText('₹18,13,879')).toHaveLength(2); // net savings and interest saved
    expect(within(rec).getByText(OPTIMIZE.rationale)).toBeInTheDocument();

    const table = screen.getByRole('region', { name: 'Ranked strategies' });
    expect(within(table).getAllByRole('row')).toHaveLength(4); // header + 3
    expect(screen.getByText(/Needs 8678 extra per month/)).toBeInTheDocument();
  });

  it('only shows refinancing fee fields once a market rate is entered', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    renderAt('/loans/l1/optimize', <OptimizationPage />, '/loans/:loanId/optimize');
    await screen.findByLabelText(/Market rate/);
    expect(screen.queryByLabelText('Processing fee (%)')).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/Market rate/), '7.5');
    expect(screen.getByLabelText('Processing fee (%)')).toBeInTheDocument();
  });

  it('saves the recommendation as a scenario on request', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    const optimize = vi
      .spyOn(api, 'optimize')
      .mockResolvedValueOnce(OPTIMIZE)
      .mockResolvedValueOnce({ ...OPTIMIZE, saved_scenario_id: 's1' });
    renderAt('/loans/l1/optimize', <OptimizationPage />, '/loans/:loanId/optimize');
    await userEvent.click(await screen.findByRole('button', { name: 'Find best strategy' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Save as scenario' }));
    expect(optimize.mock.calls[1][1].save_recommendation).toBe(true);
    expect(await screen.findByRole('link', { name: 'Open scenario builder' })).toHaveAttribute('href', '/loans/l1/scenarios');
  });

  it('surfaces API errors without losing the form', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    vi.spyOn(api, 'optimize').mockRejectedValue(Object.assign(new Error('monthly_budget must not be negative'), { code: 'INVALID_CONSTRAINT' }));
    renderAt('/loans/l1/optimize', <OptimizationPage />, '/loans/:loanId/optimize');
    await userEvent.click(await screen.findByRole('button', { name: 'Find best strategy' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('monthly_budget must not be negative');
    expect(screen.getByLabelText('Extra monthly budget (₹)')).toHaveValue(10000);
  });
});

describe('RefinancingPage', () => {
  beforeEach(() => {
    vi.spyOn(api, 'pastAnalyses').mockResolvedValue([]);
  });

  it('requires an offered rate before calling the API', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    const refinance = vi.spyOn(api, 'refinance');
    renderAt('/loans/l1/refinance', <RefinancingPage />, '/loans/:loanId/refinance');
    await userEvent.click(await screen.findByRole('button', { name: 'Analyse refinancing' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Enter the rate a new lender is offering');
    expect(refinance).not.toHaveBeenCalled();
  });

  it('prefills the market rate from the URL and renders verdict, costs and ML drivers', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    const refinance = vi.spyOn(api, 'refinance').mockResolvedValue(REFI);
    renderAt('/loans/l1/refinance?market=7.25', <RefinancingPage />, '/loans/:loanId/refinance');

    expect(await screen.findByLabelText('Offered rate (%)')).toHaveValue(7.25);
    await userEvent.click(screen.getByLabelText(/Add fees to the new loan/));
    await userEvent.click(screen.getByRole('button', { name: 'Analyse refinancing' }));

    expect(refinance).toHaveBeenCalledWith('l1', { finance_fees: true, market_rate: 7.25, processing_fee_percent: 0.5, fixed_fees: 10000 });
    expect(await screen.findByRole('heading', { name: 'Worth investigating' })).toBeInTheDocument();
    expect(screen.getByText('23 months')).toBeInTheDocument();
    expect(screen.getByRole('meter', { name: 'ML opportunity score' })).toHaveAttribute('aria-valuenow', '83');
    expect(screen.getByText('Rate gap of 1.25 points')).toBeInTheDocument();
    expect(screen.getByText(/SYNTHETIC/)).toBeInTheDocument();
  });

  it('falls back to the deterministic result when the ML model is unavailable', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    vi.spyOn(api, 'refinance').mockResolvedValue({
      ...REFI, worthwhile: false, net_savings: -12000,
      ml: { available: false, drivers: [], note: 'Model unavailable.' },
    });
    renderAt('/loans/l1/refinance?market=8.4', <RefinancingPage />, '/loans/:loanId/refinance');
    await userEvent.click(await screen.findByRole('button', { name: 'Analyse refinancing' }));
    expect(await screen.findByRole('heading', { name: 'Probably not worth it' })).toBeInTheDocument();
    expect(screen.getByText(/ML model is unavailable/)).toBeInTheDocument();
    expect(screen.queryByRole('meter')).not.toBeInTheDocument();
  });
});

describe('Past analyses and outcomes', () => {
  const PAST = [
    { prediction_id: 'p1', created_at: '2026-12-01T10:00:00Z', current_rate: 8.5, market_rate: 7.25, net_savings: 844175, deterministic_worthwhile: true, opportunity_level: 'HIGH', model_version: 'refinance-v1', outcome: null },
    { prediction_id: 'p2', created_at: '2026-11-01T10:00:00Z', current_rate: 8.5, market_rate: 8.2, net_savings: 12000, deterministic_worthwhile: false, opportunity_level: 'LOW', model_version: 'refinance-v1', outcome: { refinanced: false, refinanced_on: null, realized_net_savings: null, notes: null, worthwhile: null, recorded_at: '2026-11-20T00:00:00Z' } },
  ];

  it('lists past analyses and records a refinanced outcome', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    const past = vi.spyOn(api, 'pastAnalyses').mockResolvedValue(PAST);
    const record = vi.spyOn(api, 'recordOutcome').mockResolvedValue({});
    renderAt('/loans/l1/refinance', <RefinancingPage />, '/loans/:loanId/refinance');
    const section = await screen.findByRole('region', { name: 'Past analyses' });
    expect(within(section).getByText('Did not refinance')).toBeInTheDocument();
    await userEvent.click(within(section).getByRole('button', { name: 'Record outcome' }));
    const form = within(section).getByRole('form', { name: 'Record outcome' });
    await userEvent.click(within(form).getByRole('button', { name: 'Save outcome' }));
    expect(within(form).getByRole('alert')).toHaveTextContent(/net saving you actually realized/);
    await userEvent.type(within(form).getByLabelText('Net saving realized (₹)'), '600000');
    await userEvent.type(within(form).getByLabelText('Refinanced on'), '2027-02-01');
    await userEvent.click(within(form).getByRole('button', { name: 'Save outcome' }));
    expect(record).toHaveBeenCalledWith('p1', { refinanced: true, realized_net_savings: 600000, refinanced_on: '2027-02-01', notes: null });
    expect(past).toHaveBeenCalledTimes(2); // reloaded after saving
  });

  it('sends no savings when the loan was not refinanced', async () => {
    vi.spyOn(api, 'getLoan').mockResolvedValue(LOAN);
    vi.spyOn(api, 'pastAnalyses').mockResolvedValue(PAST.slice(0, 1));
    const record = vi.spyOn(api, 'recordOutcome').mockResolvedValue({});
    renderAt('/loans/l1/refinance', <RefinancingPage />, '/loans/:loanId/refinance');
    await userEvent.click(await screen.findByRole('button', { name: 'Record outcome' }));
    await userEvent.selectOptions(screen.getByLabelText('Did you refinance?'), 'false');
    expect(screen.queryByLabelText('Net saving realized (₹)')).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Notes (optional)'), 'Penalty too high');
    await userEvent.click(screen.getByRole('button', { name: 'Save outcome' }));
    expect(record).toHaveBeenCalledWith('p1', { refinanced: false, realized_net_savings: null, refinanced_on: null, notes: 'Penalty too high' });
  });
});

