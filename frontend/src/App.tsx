import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { api, ApiError } from "./services/api";
import type { HealthResponse } from "./types/api";
import { Layout } from "./components/Layout";
import { OverviewPage } from "./pages/OverviewPage";
import { CallMonitoringPage } from "./pages/CallMonitoringPage";
import { CallDetailPage } from "./pages/CallDetailPage";
import { ViolationsPage } from "./pages/ViolationsPage";
import { SafetyInvariantsPage } from "./pages/SafetyInvariantsPage";
import { PolicyManagementPage } from "./pages/PolicyManagementPage";
import { AgentAnalyticsPage } from "./pages/AgentAnalyticsPage";
import { PerformanceMonitoringPage } from "./pages/PerformanceMonitoringPage";
import { AuditHistoryPage } from "./pages/AuditHistoryPage";
import { ReportsPage } from "./pages/ReportsPage";

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [refreshTick, setRefreshTick] = useState(0);
  const [theme, setTheme] = useState<"light" | "dark">(
    () => (localStorage.getItem("vg-theme") === "dark" ? "dark" : "light")
  );

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("vg-theme", theme);
  }, [theme]);

  const checkHealth = useCallback(async () => {
    try {
      const status = await api.getHealth();
      setHealth(status);
      setHealthError(null);
      setLastUpdated(new Date());
    } catch (err) {
      setHealthError(err instanceof ApiError ? err.message : "Unable to reach /health");
    }
  }, []);

  const triggerRefresh = useCallback(async () => {
    setRefreshing(true);
    await checkHealth();
    setRefreshTick((n) => n + 1);
    setRefreshing(false);
  }, [checkHealth]);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  useEffect(() => {
    if (!autoRefresh) return;
    const timer = window.setInterval(() => {
      void checkHealth();
      setRefreshTick((n) => n + 1);
    }, 15_000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, checkHealth]);

  return (
    <BrowserRouter>
      <Routes>
        <Route
          element={
            <Layout
              health={health}
              healthError={healthError}
              lastUpdated={lastUpdated}
              refreshing={refreshing}
              autoRefresh={autoRefresh}
              onToggleAutoRefresh={() => setAutoRefresh((v) => !v)}
              onRefresh={() => void triggerRefresh()}
              theme={theme}
              onToggleTheme={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
            />
          }
        >
          <Route path="/" element={<OverviewPage refreshTick={refreshTick} />} />
          <Route path="/calls" element={<CallMonitoringPage refreshTick={refreshTick} />} />
          <Route path="/calls/:callId" element={<CallDetailPage refreshTick={refreshTick} />} />
          <Route path="/violations" element={<ViolationsPage refreshTick={refreshTick} />} />
          <Route path="/invariants" element={<SafetyInvariantsPage refreshTick={refreshTick} />} />
          <Route path="/policies" element={<PolicyManagementPage refreshTick={refreshTick} />} />
          <Route path="/agents" element={<AgentAnalyticsPage refreshTick={refreshTick} />} />
          <Route
            path="/performance"
            element={<PerformanceMonitoringPage refreshTick={refreshTick} />}
          />
          <Route path="/audits" element={<AuditHistoryPage refreshTick={refreshTick} />} />
          <Route path="/reports" element={<ReportsPage refreshTick={refreshTick} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}

export default App;
