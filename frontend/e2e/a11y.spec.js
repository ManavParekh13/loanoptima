import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

// Every page is checked with axe (WCAG 2.1 A/AA) in light and dark mode, after
// the page has rendered its results, so charts, tables and verdicts are covered.
// Screenshots land in e2e/.screens for manual review (git-ignored).

const PASSWORD = 'A11y-check-passw0rd!';
let session;
let loanId;

test.beforeAll(async ({ request }, info) => {
  const email = `a11y-${info.project.name}-${Date.now()}@example.com`;
  const reg = await request.post('/api/v1/auth/register', { data: { email, password: PASSWORD } });
  expect(reg.status(), await reg.text()).toBe(201);
  session = await reg.json();
  const loan = await request.post('/api/v1/loans', {
    headers: { Authorization: `Bearer ${session.access_token}` },
    data: { name: 'Home loan', loan_type: 'home', principal: 5000000, annual_interest_rate: 8.5, tenure_months: 240, start_date: '2026-01-05' },
  });
  expect(loan.status(), await loan.text()).toBe(201);
  loanId = (await loan.json()).id;
});

async function signedIn(page) {
  await page.addInitScript(
    ([a, r]) => {
      localStorage.setItem('loanoptima.token', a);
      localStorage.setItem('loanoptima.refresh', r);
    },
    [session.access_token, session.refresh_token],
  );
}

async function audit(page, name, info) {
  await page.screenshot({ path: `e2e/.screens/${info.project.name}-${name}.png`, fullPage: true });
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.help} -> ${v.nodes.map((n) => n.target.join(' ')).slice(0, 3).join(' | ')}`);
  expect(summary, `axe violations on ${name}`).toEqual([]);
}

test('login page', async ({ page }, info) => {
  await page.goto('/login');
  await expect(page.getByRole('button', { name: /sign in/i })).toBeVisible();
  await audit(page, 'login', info);
});

test('login form shows field errors accessibly', async ({ page }, info) => {
  await page.goto('/login');
  await page.getByRole('button', { name: /sign in/i }).click();
  await audit(page, 'login-errors', info);
});

test('dashboard', async ({ page }, info) => {
  await signedIn(page);
  await page.goto('/');
  await expect(page.getByRole('link', { name: 'Home loan' })).toBeVisible();
  await page.getByLabel(/market interest rate/i).fill('7.4');
  await audit(page, 'dashboard', info);
});

test('new loan form, with floating-rate and step-up fields open', async ({ page }, info) => {
  await signedIn(page);
  await page.goto('/loans/new');
  await page.getByLabel('Repayment', { exact: true }).selectOption('step_up');
  await page.getByLabel('Interest rate type', { exact: true }).selectOption('floating');
  await page.getByRole('button', { name: '+ Add rate reset' }).click();
  await page.getByRole('button', { name: 'Create loan' }).click();
  await audit(page, 'loan-form', info);
});

test('quarterly floating step-up loan end to end', async ({ page }, info) => {
  await signedIn(page);
  await page.goto('/loans/new');
  await page.getByLabel('Loan name', { exact: true }).fill('Quarterly floating');
  await page.getByLabel('Principal (₹)', { exact: true }).fill('3000000');
  await page.getByLabel('Annual interest rate (%)', { exact: true }).fill('9');
  await page.getByLabel('Tenure (months)', { exact: true }).fill('180');
  await page.getByLabel('Installment frequency', { exact: true }).selectOption('quarterly');
  await page.getByLabel('Repayment', { exact: true }).selectOption('step_up');
  await page.getByLabel('Yearly step-up (%)', { exact: true }).fill('2');
  await page.getByLabel('Interest rate type', { exact: true }).selectOption('floating');
  await page.getByRole('button', { name: '+ Add rate reset' }).click();
  await page.getByLabel('Effective from', { exact: true }).fill('2029-04-01');
  await page.getByLabel('New rate (%)', { exact: true }).fill('9.75');
  await page.getByRole('button', { name: 'Create loan' }).click();
  await expect(page.getByText('EMI per quarter')).toBeVisible();
  await expect(page.getByText(/Floating rate · step-up 2%\/yr · quarterly/)).toBeVisible();
  await audit(page, 'loan-structured', info);
});

test('sign out ends the session on the server', async ({ page, request }) => {
  await page.goto('/login');
  const email = `signout-${Date.now()}@example.com`;
  const reg = await (await request.post('/api/v1/auth/register', { data: { email, password: PASSWORD } })).json();
  await page.evaluate(([a, r]) => {
    localStorage.setItem('loanoptima.token', a);
    localStorage.setItem('loanoptima.refresh', r);
  }, [reg.access_token, reg.refresh_token]);
  await page.goto('/');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('button', { name: /sign in/i })).toBeVisible();
  await expect
    .poll(async () => (await request.get('/api/v1/auth/me', { headers: { Authorization: `Bearer ${reg.access_token}` } })).status())
    .toBe(401);
});

test('loan details with charts and schedule', async ({ page }, info) => {
  await signedIn(page);
  await page.goto(`/loans/${loanId}`);
  await expect(page.getByText('Outstanding principal').first()).toBeVisible();
  await audit(page, 'loan-details', info);
});

test('scenario builder', async ({ page }, info) => {
  await signedIn(page);
  await page.goto(`/loans/${loanId}/scenarios`);
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await audit(page, 'scenarios', info);
});

test('optimization with results', async ({ page }, info) => {
  await signedIn(page);
  await page.goto(`/loans/${loanId}/optimize`);
  await page.getByLabel('Lump sum available now (₹)').fill('300000');
  await page.getByLabel(/Market rate/).fill('7.5');
  await page.getByRole('button', { name: 'Find best strategy' }).click();
  await expect(page.getByText('Recommended')).toBeVisible();
  await audit(page, 'optimization', info);
});

test('refinancing with ML assessment', async ({ page }, info) => {
  await signedIn(page);
  await page.goto(`/loans/${loanId}/refinance?market=7.25`);
  await page.getByRole('button', { name: 'Analyse refinancing' }).click();
  await expect(page.getByRole('heading', { name: 'ML opportunity assessment' })).toBeVisible();
  await page.getByRole('button', { name: 'Record outcome' }).first().click();
  await expect(page.getByRole('form', { name: 'Record outcome' })).toBeVisible();
  await audit(page, 'refinancing', info);
});
