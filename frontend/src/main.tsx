import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "sonner";
import "@fontsource-variable/manrope";
import "./index.css";
import { AuthProvider, useAuth } from "@/lib/auth";
import type { Role } from "@/lib/types";
import AppShell from "@/components/AppShell";
import { Spinner } from "@/components/ui";
import { ForcedChangePage, ForcedTwoFactorPage, LoginPage, SetupPage } from "@/pages/Auth";
import DashboardPage from "@/pages/Dashboard";
import EmployeesPage from "@/pages/Employees";
import { ActivityPage, ProfilePage, TeamPage } from "@/pages/Other";
import TasksPage from "@/pages/Tasks";
import EmailPage from "@/pages/Email";
import CalendarPage from "@/pages/Calendar";
import TimeOffPage from "./pages/TimeOff";
import ImportPage from "@/pages/Import";
import DelegatePage from "@/pages/Delegate";
import MeetingsPage from "@/pages/Meetings";
import JiraPage from "@/pages/Jira";
import AssistantPage from "@/pages/Assistant";
import IntegrationsPage from "@/pages/Integrations";
import ProjectsPage, { ProjectPage } from "@/pages/Projects";
import PlanningPage from "@/pages/Planning";
import TimesheetsPage from "@/pages/Timesheets";
import ApprovalsPage from "@/pages/Approvals";
import ReportsPage from "@/pages/Reports";

if (localStorage.getItem("cos.theme") === "dark") document.documentElement.classList.add("dark");

const qc = new QueryClient({ defaultOptions: { queries: { retry: (n, e) => n < 1 && (e as { status?: number }).status !== 401 && (e as { status?: number }).status !== 403, staleTime: 15_000 } } });

function Protected({ children, roles }: { children: ReactNode; roles?: Role[] }) {
  const { user, loading } = useAuth();
  if (loading) return <Spinner />;
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) return <Navigate to="/change-password" replace />;
  if (user.must_setup_2fa) return <Navigate to="/setup-2fa" replace />;
  if (roles && !roles.includes(user.role)) return <Navigate to="/" replace />;
  return <>{children}</>;
}

function Public({ children }: { children: ReactNode }) {
  const { loading } = useAuth();
  return loading ? <Spinner /> : <>{children}</>;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<Public><LoginPage /></Public>} />
            <Route path="/setup" element={<Public><SetupPage /></Public>} />
            <Route path="/change-password" element={<Public><ForcedChangePage /></Public>} />
            <Route path="/setup-2fa" element={<Public><ForcedTwoFactorPage /></Public>} />
            <Route element={<Protected><AppShell /></Protected>}>
              <Route index element={<DashboardPage />} />
              <Route path="team" element={<Protected roles={["employee", "team_lead", "manager"]}><TeamPage /></Protected>} />
              <Route path="employees" element={<Protected roles={["hr"]}><EmployeesPage /></Protected>} />
              <Route path="projects" element={<ProjectsPage />} />
              <Route path="planning" element={<PlanningPage />} />
              <Route path="timesheets" element={<TimesheetsPage />} />
              <Route path="approvals" element={<Protected roles={["team_lead", "manager", "hr"]}><ApprovalsPage /></Protected>} />
              <Route path="reports" element={<ReportsPage />} />
              <Route path="projects/:id" element={<ProjectPage />} />
              <Route path="integrations" element={<Protected roles={["hr"]}><IntegrationsPage /></Protected>} />
              <Route path="assistant" element={<AssistantPage />} />
              <Route path="jira" element={<Protected roles={["team_lead", "manager", "hr"]}><JiraPage /></Protected>} />
              <Route path="meetings" element={<MeetingsPage />} />
              <Route path="delegate" element={<Protected roles={["team_lead", "manager", "hr"]}><DelegatePage /></Protected>} />
              <Route path="import" element={<Protected roles={["hr"]}><ImportPage /></Protected>} />
              <Route path="activity" element={<Protected roles={["hr"]}><ActivityPage /></Protected>} />
              <Route path="tasks" element={<TasksPage />} />
              <Route path="email" element={<EmailPage />} />
              <Route path="calendar" element={<CalendarPage />} />
              <Route path="leave" element={<TimeOffPage />} />
              <Route path="holidays" element={<Navigate to="/leave?tab=holidays" replace />} />
              <Route path="profile" element={<ProfilePage />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
          <Toaster richColors position="top-right" />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);

// Installable app: the service worker keeps only the app's own files (never /api data).
// It needs HTTPS or localhost, and runs on the built app ("npm run phone"), not in "npm run dev".
if ("serviceWorker" in navigator && import.meta.env.PROD && window.isSecureContext) {
  window.addEventListener("load", () => { navigator.serviceWorker.register("/sw.js").catch(() => {}); });
}
