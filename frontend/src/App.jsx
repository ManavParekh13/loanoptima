import { Suspense, lazy } from 'react';
import { Link, Route, Routes } from 'react-router-dom';
import Layout, { RequireAuth } from './components/Layout';
import { EmptyState, Loading } from './components/ui';

// Each page is its own chunk; recharts only loads with the pages that draw charts.
const AuthPage = lazy(() => import('./pages/AuthPage'));
const DashboardPage = lazy(() => import('./pages/DashboardPage'));
const LoanDetailsPage = lazy(() => import('./pages/LoanDetailsPage'));
const LoanFormPage = lazy(() => import('./pages/LoanFormPage'));
const OptimizationPage = lazy(() => import('./pages/OptimizationPage'));
const RefinancingPage = lazy(() => import('./pages/RefinancingPage'));
const ScenarioBuilderPage = lazy(() => import('./pages/ScenarioBuilderPage'));

function NotFound() {
  return (
    <EmptyState title="Page not found" action={<Link className="btn" to="/">Back to dashboard</Link>}>
      The page you were looking for does not exist.
    </EmptyState>
  );
}

export default function App() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/login" element={<AuthPage mode="login" />} />
        <Route path="/register" element={<AuthPage mode="register" />} />
        <Route
          element={
            <RequireAuth>
              <Layout />
            </RequireAuth>
          }
        >
          <Route index element={<DashboardPage />} />
          <Route path="loans/new" element={<LoanFormPage />} />
          <Route path="loans/:loanId" element={<LoanDetailsPage />} />
          <Route path="loans/:loanId/edit" element={<LoanFormPage />} />
          <Route path="loans/:loanId/scenarios" element={<ScenarioBuilderPage />} />
          <Route path="loans/:loanId/optimize" element={<OptimizationPage />} />
          <Route path="loans/:loanId/refinance" element={<RefinancingPage />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
