import { useEffect, useState } from "react";
import { api, getStoredToken, setUnauthorizedHandler } from "./api/client";
import type { AuthUser } from "./types";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ExemplarBankPage } from "./pages/ExemplarBankPage";
import { DatasetsLeakagePage } from "./pages/DatasetsLeakagePage";
import { ExperimentsPage } from "./pages/ExperimentsPage";
import { ResultsTracesPage } from "./pages/ResultsTracesPage";
import { SettingsPage } from "./pages/SettingsPage";
import { AccessControlPage } from "./pages/AccessControlPage";

type Tab = "overview" | "exemplars" | "datasets" | "experiments" | "results" | "access" | "settings";

const NAV_ITEMS: Array<{ id: Tab; label: string; requiredPermission?: string; icon: JSX.Element }> = [
  {
    id: "overview",
    label: "Overview",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="3" width="7" height="7" rx="1.5" />
        <rect x="14" y="3" width="7" height="7" rx="1.5" />
        <rect x="3" y="14" width="7" height="7" rx="1.5" />
        <rect x="14" y="14" width="7" height="7" rx="1.5" />
      </svg>
    ),
  },
  {
    id: "exemplars",
    label: "Exemplar Bank",
    requiredPermission: "exemplars:read",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
        <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
      </svg>
    ),
  },
  {
    id: "datasets",
    label: "Datasets & Leakage",
    requiredPermission: "datasets:read",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
        <path d="m9 12 2 2 4-4" />
      </svg>
    ),
  },
  {
    id: "experiments",
    label: "Experiments",
    requiredPermission: "experiments:run",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <path d="M9 3h6" />
        <path d="M10 9V3" />
        <path d="M14 9V3" />
        <path d="M6.8 15a5 5 0 1 0 10.4 0L14 9h-4l-3.2 6Z" />
      </svg>
    ),
  },
  {
    id: "results",
    label: "Results & Traces",
    requiredPermission: "experiments:read",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <path d="M3 3v18h18" />
        <path d="m7 14 4-4 4 4 5-6" />
      </svg>
    ),
  },
  {
    id: "access",
    label: "Access Control",
    requiredPermission: "users:manage",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="11" width="18" height="11" rx="2" />
        <path d="M7 11V7a5 5 0 0 1 10 0v4" />
      </svg>
    ),
  },
  {
    id: "settings",
    label: "Settings",
    requiredPermission: "settings:read",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="12" cy="12" r="3" />
        <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
      </svg>
    ),
  },
];

export function App() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [checkingAuth, setCheckingAuth] = useState<boolean>(Boolean(getStoredToken()));
  const [tab, setTab] = useState<Tab>("overview");
  const [activeRunId, setActiveRunId] = useState<string | null>(null);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setTab("overview");
    });
    if (!getStoredToken()) {
      setCheckingAuth(false);
      return;
    }
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => api.logout())
      .finally(() => setCheckingAuth(false));
  }, []);

  if (checkingAuth) {
    return (
      <div className="login-shell">
        <div className="card">Restoring session...</div>
      </div>
    );
  }

  if (!user) {
    return (
      <LoginPage
        onAuthenticated={(u) => {
          setUser(u);
          setTab("overview");
        }}
      />
    );
  }

  const can = (perm?: string) => !perm || user.permissions.includes(perm);
  const visibleNav = NAV_ITEMS.filter((item) => can(item.requiredPermission));

  const openRun = (id: string) => {
    setActiveRunId(id);
    setTab("results");
  };

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 2 3 7l9 5 9-5-9-5Z" />
              <path d="m3 12 9 5 9-5" />
              <path d="m3 17 9 5 9-5" />
            </svg>
          </div>
          <div className="brand-text">
            <h1>FewShotLab</h1>
            <span className="brand-subtitle">Topic 8 Workbench</span>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="Primary navigation">
          <div className="sidebar-section-label">Workspace</div>
          {visibleNav.map((item) => (
            <button
              key={item.id}
              className={`nav-btn ${tab === item.id ? "active" : ""}`}
              onClick={() => setTab(item.id)}
              aria-current={tab === item.id ? "page" : undefined}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="user-chip">
            <code>{user.username}</code>
            <span className={`badge role-${user.role}`}>{user.role}</span>
          </div>
          <button
            className="btn secondary sm"
            style={{ width: "100%", marginTop: 4 }}
            onClick={() => {
              api.logout();
              setUser(null);
              setTab("overview");
            }}
          >
            Sign Out
          </button>
        </div>
      </aside>

      <main className="main">
        <div key={tab} className="page-enter">
          {tab === "overview" && (
            <OverviewPage
              onSelectRun={openRun}
              onNavigate={(t) => setTab(t as Tab)}
              canRunExperiments={can("experiments:run")}
            />
          )}
          {tab === "exemplars" && <ExemplarBankPage canWrite={can("exemplars:write")} />}
          {tab === "datasets" && <DatasetsLeakagePage />}
          {tab === "experiments" && can("experiments:run") && (
            <ExperimentsPage onSelectRun={openRun} />
          )}
          {tab === "results" && (
            <ResultsTracesPage runId={activeRunId} currentUser={user} />
          )}
          {tab === "access" && can("users:manage") && <AccessControlPage />}
          {tab === "settings" && <SettingsPage />}
        </div>
      </main>
    </div>
  );
}
