import { Link, Route, Routes } from 'react-router-dom';
import Layout, { RequireAuth } from './components/Layout';
import { EmptyState } from './components/ui';
import AuthPage from './pages/AuthPage';
import DashboardPage from './pages/DashboardPage';
import LoanDetailsPage from './pages/LoanDetailsPage';
import LoanFormPage from './pages/LoanFormPage';
import OptimizationPage from './pages/OptimizationPage';
import RefinancingPage from './pages/RefinancingPage';
import ScenarioBuilderPage from './pages/ScenarioBuilderPage';

function NotFound() {
  return (
    <EmptyState title="Page not found" action={<Link className="btn" to="/">Back to dashboard</Link>}>
      The page you were looking for does not exist.
    </EmptyState>
  );
}

export default function App() {
  return (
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
  );
}
