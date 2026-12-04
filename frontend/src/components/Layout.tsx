import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  ExternalLink,
  FileBarChart2,
  History,
  LayoutDashboard,
  Menu,
  Moon,
  PhoneCall,
  RefreshCw,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sun,
  Users,
  X,
} from "lucide-react";
import type { HealthResponse } from "../types/api";

const NAV_ITEMS = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/calls", label: "Call Monitoring", icon: PhoneCall },
  { to: "/violations", label: "Violations", icon: AlertTriangle },
  { to: "/invariants", label: "Safety Invariants", icon: ShieldAlert },
  { to: "/policies", label: "Policy Management", icon: ShieldCheck },
  { to: "/agents", label: "Agent Analytics", icon: Users },
  { to: "/performance", label: "Performance Monitoring", icon: Activity },
  { to: "/audits", label: "Audit History", icon: History },
  { to: "/reports", label: "Reports", icon: FileBarChart2 },
];

const ROUTE_TITLES: Record<string, { title: string; subtitle: string }> = {
  "/": {
    title: "Safety Monitoring Overview",
    subtitle: "Live audit metrics, invariant outcomes, and queue telemetry",
  },
  "/calls": {
    title: "Call Monitoring",
    subtitle: "Searchable queue and safety audit inspection across submitted calls",
  },
  "/violations": {
    title: "Confirmed Violations",
    subtitle: "Evidence-backed policy failures requiring operator review",
  },
  "/invariants": {
    title: "Safety Invariants",
    subtitle: "Configured deterministic checks and observed evaluation statistics",
  },
  "/policies": {
    title: "Policy Management",
    subtitle: "Immutable versioned policy bundles and SHA-256 verification digests",
  },
  "/agents": {
    title: "Agent Analytics",
    subtitle: "Compliance rates, risk scores, and violation distribution by agent",
  },
  "/performance": {
    title: "Performance Monitoring",
    subtitle: "SQLite durable queue latency, throughput, and worker lease state",
  },
  "/audits": {
    title: "Audit History",
    subtitle: "Immutable append-only evaluation runs and cryptographic policy references",
  },
  "/reports": {
    title: "Compliance Reports",
    subtitle: "Export verified JSON and CSV audit summaries from persisted backend data",
  },
};

export function Layout({
  health,
  healthError,
  lastUpdated,
  refreshing,
  autoRefresh,
  onToggleAutoRefresh,
  onRefresh,
  theme,
  onToggleTheme,
}: {
  health: HealthResponse | null;
  healthError: string | null;
  lastUpdated: Date | null;
  refreshing: boolean;
  autoRefresh: boolean;
  onToggleAutoRefresh: () => void;
  onRefresh: () => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const location = useLocation();
  const isDetail = location.pathname.startsWith("/calls/") && location.pathname !== "/calls";
  const headerMeta = isDetail
    ? {
        title: "Call Safety Investigation",
        subtitle: "Conversation transcript, cited evidence spans, and invariant breakdown",
      }
    : (ROUTE_TITLES[location.pathname] ?? ROUTE_TITLES["/"]);

  const todayText = new Date().toLocaleDateString(undefined, {
    weekday: "short",
    year: "numeric",
    month: "short",
    day: "numeric",
  });

  const healthDotClass = healthError
    ? "down"
    : health?.status === "ok" && health.workers_running
      ? "ok"
      : "warn";

  const healthLabel = healthError
    ? "API Unreachable"
    : health
      ? `Healthy · ${health.worker_concurrency} workers`
      : "Checking...";

  return (
    <div className="app-shell">
      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <div className="sidebar-brand">
          <div
            style={{
              width: 34,
              height: 34,
              borderRadius: 8,
              background: "#1e3a8a",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              border: "1px solid rgba(96,165,250,0.4)",
            }}
          >
            <Shield size={18} color="#ffffff" />
          </div>
          <div>
            <div className="sidebar-brand-title">VoiceGuard</div>
            <div className="sidebar-brand-subtitle">Safety Platform</div>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="Main navigation">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}
              onClick={() => setSidebarOpen(false)}
            >
              <Icon size={16} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <a href="/docs" target="_blank" rel="noreferrer">
            <ExternalLink size={13} />
            <span>OpenAPI Swagger (/docs)</span>
          </a>
          <a href="/api/v1/info" target="_blank" rel="noreferrer">
            <ExternalLink size={13} />
            <span>API Manifest (/api/v1/info)</span>
          </a>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="btn btn-sm mobile-menu-btn"
              onClick={() => setSidebarOpen((v) => !v)}
              aria-label="Toggle navigation"
            >
              {sidebarOpen ? <X size={16} /> : <Menu size={16} />}
            </button>
            <div className="topbar-brand-compact">
              <Shield size={18} color="var(--accent-blue)" />
              <span>VoiceGuard</span>
            </div>
            <div className="topbar-title-group">
              <h1>{headerMeta.title}</h1>
              <p>{headerMeta.subtitle}</p>
            </div>
          </div>

          <div className="topbar-right">
            <div className="health-pill" title={healthError ?? "Backend health status"}>
              <span className={`health-dot ${healthDotClass}`} />
              <span>{healthLabel}</span>
            </div>
            <div className="date-chip" title="Current date">
              {todayText}
              {lastUpdated ? ` · Synced ${lastUpdated.toLocaleTimeString()}` : ""}
            </div>
            <button
              type="button"
              className="btn btn-sm"
              onClick={onToggleAutoRefresh}
              title="Toggle 15-second automatic refresh"
            >
              <span>Auto: {autoRefresh ? "ON" : "OFF"}</span>
            </button>
            <button type="button" className="btn btn-sm" onClick={onRefresh} disabled={refreshing}>
              <RefreshCw size={14} />
              <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={onToggleTheme}
              aria-label="Toggle light/dark mode"
              title="Toggle light/dark mode"
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
            </button>
          </div>
        </header>

        <main className="page-content">
          {healthError && (
            <div className="banner banner-error">
              <span>
                Backend health check failed: <strong>{healthError}</strong>. Verify FastAPI is
                running at <code>http://127.0.0.1:8000</code>.
              </span>
            </div>
          )}
          <Outlet />
        </main>
      </div>
    </div>
  );
}
