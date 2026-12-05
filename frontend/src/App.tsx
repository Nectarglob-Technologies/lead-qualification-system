import { Navigate, Route, Routes } from "react-router";

import { useAuth } from "./auth/AuthContext";
import { RequireAuth } from "./auth/RequireAuth";
import { homeFor, OPERATORS } from "./auth/roles";
import { Layout } from "./components/Layout";
import { ChangePasswordPage } from "./pages/account/ChangePasswordPage";
import { ConsolePage } from "./pages/console/ConsolePage";
import { ImportBatchPage } from "./pages/imports/ImportBatchPage";
import { ImportHistoryPage } from "./pages/imports/ImportHistoryPage";
import { ImportWizardPage } from "./pages/imports/ImportWizardPage";
import { DuplicatesPage } from "./pages/leads/DuplicatesPage";
import { LeadDetailPage } from "./pages/leads/LeadDetailPage";
import { LeadsPage } from "./pages/leads/LeadsPage";
import { LoginPage } from "./pages/LoginPage";
import { CampaignsPage } from "./pages/CampaignsPage";
import { MyLeadsPage } from "./pages/MyLeadsPage";
import { ReportsPage } from "./pages/ReportsPage";
import { StaffPage } from "./pages/StaffPage";
import { TemplatesPage } from "./pages/TemplatesPage";
import { StatusPage } from "./pages/StatusPage";
import { SuppressionPage } from "./pages/SuppressionPage";

function Home() {
  const { user } = useAuth();
  return <Navigate to={user ? homeFor(user.role) : "/login"} replace />;
}

function NotFound() {
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p className="muted">Use the menu on the left.</p>
    </div>
  );
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<Home />} />
        <Route path="status" element={<StatusPage />} />
        <Route path="account/password" element={<ChangePasswordPage />} />
        <Route path="leads" element={<RequireAuth roles={OPERATORS}><LeadsPage /></RequireAuth>} />
        <Route path="leads/:id" element={<RequireAuth roles={OPERATORS}><LeadDetailPage /></RequireAuth>} />
        <Route path="duplicates" element={<RequireAuth roles={OPERATORS}><DuplicatesPage /></RequireAuth>} />
        <Route path="imports" element={<RequireAuth roles={OPERATORS}><ImportHistoryPage /></RequireAuth>} />
        <Route path="imports/new" element={<RequireAuth roles={OPERATORS}><ImportWizardPage /></RequireAuth>} />
        <Route path="imports/:id" element={<RequireAuth roles={OPERATORS}><ImportBatchPage /></RequireAuth>} />
        <Route path="suppression" element={<RequireAuth roles={OPERATORS}><SuppressionPage /></RequireAuth>} />
        <Route path="console" element={<RequireAuth roles={OPERATORS}><ConsolePage /></RequireAuth>} />
        <Route path="campaigns" element={<RequireAuth roles={OPERATORS}><CampaignsPage /></RequireAuth>} />
        <Route path="my-leads" element={<MyLeadsPage />} />
        <Route path="staff" element={<RequireAuth roles={OPERATORS}><StaffPage /></RequireAuth>} />
        <Route path="templates" element={<RequireAuth roles={OPERATORS}><TemplatesPage /></RequireAuth>} />
        <Route path="reports" element={<RequireAuth roles={OPERATORS}><ReportsPage /></RequireAuth>} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
