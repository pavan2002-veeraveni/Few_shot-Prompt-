import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AuthUser } from "../types";

const DEMO_ACCOUNTS = [
  { username: "admin", password: "Admin@123", role: "admin", desc: "Full access + User & Audit management" },
  { username: "researcher", password: "Research@123", role: "researcher", desc: "Edit exemplars, launch & cancel runs" },
  { username: "viewer", password: "Viewer@123", role: "viewer", desc: "Read-only inspection of datasets & results" },
];

export function LoginPage({ onAuthenticated }: { onAuthenticated: (user: AuthUser) => void }) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("Admin@123");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const user = await api.login(username, password);
      onAuthenticated(user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-shell">
      <div className="login-card card">
        <div className="brand" style={{ padding: 0, marginBottom: 18 }}>
          <div className="brand-mark" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 2 3 7l9 5 9-5-9-5Z" />
              <path d="m3 12 9 5 9-5" />
              <path d="m3 17 9 5 9-5" />
            </svg>
          </div>
          <div className="brand-text">
            <h1>FewShotLab</h1>
            <span className="brand-subtitle">Role-Based Access Sign In</span>
          </div>
        </div>

        <form onSubmit={submit}>
          <label>
            Username
            <input
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="admin, researcher, or viewer"
              required
            />
          </label>
          <label style={{ marginTop: 12 }}>
            Password
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>

          {error && (
            <div className="alert err inline-feedback">
              <span>{error}</span>
            </div>
          )}

          <button className="btn" type="submit" disabled={loading} style={{ width: "100%", marginTop: 18 }}>
            {loading ? "Signing in..." : "Sign In"}
          </button>
        </form>

        <div className="demo-accounts">
          <div className="sidebar-section-label" style={{ padding: 0, marginBottom: 8 }}>
            Quick Fill Demo Roles
          </div>
          {DEMO_ACCOUNTS.map((acct) => (
            <button
              key={acct.username}
              type="button"
              className="demo-role-btn"
              onClick={() => {
                setUsername(acct.username);
                setPassword(acct.password);
                setError("");
              }}
            >
              <div>
                <span className={`badge role-${acct.role}`}>{acct.role}</span>{" "}
                <code>{acct.username}</code>
              </div>
              <span className="muted" style={{ fontSize: "0.75rem" }}>{acct.desc}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
