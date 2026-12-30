import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { ActivityPage } from "@/pages/Activity";
import { Approvals } from "@/pages/Approvals";
import { Briefing } from "@/pages/Briefing";
import { Commitments } from "@/pages/Commitments";
import { CustomerDetail } from "@/pages/CustomerDetail";
import { Customers } from "@/pages/Customers";
import { DealDetail } from "@/pages/DealDetail";
import { Deals } from "@/pages/Deals";
import { FilesPage } from "@/pages/Files";
import { Forecast } from "@/pages/Forecast";
import { Insights } from "@/pages/Insights";
import { Integrations } from "@/pages/Integrations";
import { LiveEnvironmentPage } from "@/pages/LiveEnvironment";
import { Overview } from "@/pages/Overview";
import { RealEmailFolderPage, RealFeedTodayPage } from "@/pages/RealFeed";
import { SettingsPage } from "@/pages/Settings";
import { SyntheticTimelinePage } from "@/pages/SyntheticTimeline";
import { SyntheticActivityPage } from "@/pages/synthetic/Activity";
import { SyntheticCrmUpdatesPage } from "@/pages/synthetic/CrmUpdates";
import { SyntheticCustomerDetailPage } from "@/pages/synthetic/CustomerDetail";
import { SyntheticCustomersPage } from "@/pages/synthetic/Customers";
import { SyntheticInsightsPage } from "@/pages/synthetic/Insights";
import { SyntheticOpportunitiesPage } from "@/pages/synthetic/Opportunities";
import { SyntheticOpportunityDetailPage } from "@/pages/synthetic/OpportunityDetail";
import { SyntheticStatusPage } from "@/pages/synthetic/Status";
import { SyntheticTodayPage } from "@/pages/synthetic/Today";
import { SystemStatus } from "@/pages/SystemStatus";

export function App() {
  return (
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<Overview />} />
          <Route path="briefing" element={<Briefing />} />
          <Route path="deals" element={<Deals />} />
          <Route path="deals/:id" element={<DealDetail />} />
          <Route path="customers" element={<Customers />} />
          <Route path="customers/:id" element={<CustomerDetail />} />
          <Route path="commitments" element={<Commitments />} />
          <Route path="approvals" element={<Approvals />} />
          <Route path="forecast" element={<Forecast />} />
          <Route path="files" element={<FilesPage />} />
          <Route path="activity" element={<ActivityPage />} />
          <Route path="insights" element={<Insights />} />
          <Route path="integrations" element={<Integrations />} />
          <Route path="status" element={<SystemStatus />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="live" element={<LiveEnvironmentPage />} />
          <Route path="real" element={<RealFeedTodayPage />} />
          <Route path="real/email" element={<RealEmailFolderPage />} />
          <Route path="synthetic" element={<SyntheticTodayPage />} />
          <Route path="synthetic/activity" element={<SyntheticActivityPage />} />
          <Route path="synthetic/opportunities" element={<SyntheticOpportunitiesPage />} />
          <Route path="synthetic/opportunities/:id" element={<SyntheticOpportunityDetailPage />} />
          <Route path="synthetic/customers" element={<SyntheticCustomersPage />} />
          <Route path="synthetic/customers/:id" element={<SyntheticCustomerDetailPage />} />
          <Route path="synthetic/insights" element={<SyntheticInsightsPage />} />
          <Route path="synthetic/crm-updates" element={<SyntheticCrmUpdatesPage />} />
          <Route path="synthetic/status" element={<SyntheticStatusPage />} />
          <Route path="synthetic/timeline" element={<SyntheticTimelinePage />} />
          <Route path="synthetic-timeline" element={<Navigate to="/synthetic/timeline" replace />} />
          <Route path="*" element={<p className="text-sm text-muted">That page is not in the command centre.</p>} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
