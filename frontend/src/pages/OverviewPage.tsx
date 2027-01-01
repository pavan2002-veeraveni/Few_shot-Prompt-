import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { DatasetSummary, ExperimentRunSummary, SafeSettings } from "../types";

interface OverviewProps {
  onSelectRun?: (id: string) => void;
  onNavigate?: (tab: string) => void;
  canRunExperiments?: boolean;
}

export function OverviewPage({ onSelectRun, onNavigate, canRunExperiments = true }: OverviewProps) {
  const [health, setHealth] = useState<string>("checking...");
  const [healthOk, setHealthOk] = useState<boolean | null>(null);
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [runs, setRuns] = useState<ExperimentRunSummary[]>([]);
  const [settings, setSettings] = useState<SafeSettings | null>(null);

  useEffect(() => {
    api
      .health()
      .then((h) => {
        setHealth(`${h.status} · ${h.database}`);
        setHealthOk(h.status === "ok");
      })
      .catch(() => {
        setHealth("unreachable");
        setHealthOk(false);
      });
    api.listDatasets().then((d) => setDatasets(d.datasets)).catch(() => {});
    api.listExperiments().then((r) => setRuns(r.runs)).catch(() => {});
    api.getSettings().then(setSettings).catch(() => {});
  }, []);

  const totalItems = datasets.reduce((acc, d) => acc + d.item_count, 0);

  return (
    <div>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Dashboard</div>
          <h2>Overview &amp; Readiness</h2>
          <p className="page-subtitle">
            Monitor backend health, loaded evaluation datasets, active provider mode, and recent few-shot experiment runs.
          </p>
        </div>
        {onNavigate && canRunExperiments && (
          <button className="btn" onClick={() => onNavigate("experiments")}>
            Launch Experiment
          </button>
        )}
      </header>

      <div className="grid kpi-grid">
        <div className={`card stat-card ${healthOk === true ? "stat-ok" : healthOk === false ? "stat-err" : ""}`}>
          <div className="stat-top">
            <span className="stat-label">Backend &amp; DB</span>
            <span className="stat-icon" aria-hidden="true">
              <span className={`status-dot ${healthOk === true ? "ok" : healthOk === false ? "err" : "warn pulse"}`} />
            </span>
          </div>
          <div className="stat-value compact">{health}</div>
          <div className="stat-meta">{healthOk ? "API & PostgreSQL ready" : "Checking connectivity"}</div>
        </div>

        <div className="card stat-card">
          <div className="stat-top">
            <span className="stat-label">Datasets Loaded</span>
            <span className="stat-icon" aria-hidden="true">DB</span>
          </div>
          <div className="stat-value">{datasets.length}</div>
          <div className="stat-meta">{totalItems} total curated &amp; test items</div>
        </div>

        <div className={`card stat-card ${settings?.openai_configured ? "stat-ok" : "stat-warn"}`}>
          <div className="stat-top">
            <span className="stat-label">Provider Mode</span>
            <span className="stat-icon" aria-hidden="true">AI</span>
          </div>
          <div className="stat-value compact">
            {settings?.openai_configured ? "OpenAI + Mock" : "Deterministic Mock"}
          </div>
          <div className="stat-meta">
            {settings?.openai_configured ? settings.openai_model : "Zero-key local simulation"}
          </div>
        </div>

        <div className="card stat-card stat-violet">
          <div className="stat-top">
            <span className="stat-label">Experiment Runs</span>
            <span className="stat-icon" aria-hidden="true">#</span>
          </div>
          <div className="stat-value">{runs.length}</div>
          <div className="stat-meta">
            {runs.filter((r) => r.status === "completed").length} completed runs
          </div>
        </div>
      </div>

      {!settings?.openai_configured && (
        <div className="alert warn">
          <span className="badge warn">Mock Mode Active</span>
          <div className="alert-body">
            <span>
              <code>OPENAI_API_KEY</code> is not set in the backend environment. All experiments run reproducibly in deterministic mock mode.
            </span>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Recent Experiment Runs</h3>
            <p className="card-description">Click any run to inspect its summary metrics, artifacts, and execution trace.</p>
          </div>
          <span className="badge info">{runs.length} total</span>
        </div>

        {runs.length === 0 ? (
          <div className="empty-state">
            <div className="empty-state-icon" aria-hidden="true">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                <path d="M9 3h6M10 9V3M14 9V3M6.8 15a5 5 0 1 0 10.4 0L14 9h-4l-3.2 6Z" />
              </svg>
            </div>
            <h3>No experiment runs yet</h3>
            <p>Launch a static vs. dynamic comparison, shot curve, order-effect study, or leakage audit from the Experiments tab.</p>
            {onNavigate && canRunExperiments && (
              <button className="btn secondary sm" onClick={() => onNavigate("experiments")}>
                Go to Experiments
              </button>
            )}
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Task</th>
                  <th>Provider</th>
                  <th>Seed</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr
                    key={r.id}
                    className={onSelectRun ? "clickable" : undefined}
                    onClick={() => onSelectRun?.(r.id)}
                  >
                    <td><code>{r.id.slice(0, 8)}</code></td>
                    <td className="cell-text">{r.task_type.replace(/_/g, " ")}</td>
                    <td>{r.provider_identity}</td>
                    <td className="num" style={{ textAlign: "left" }}>{r.seed}</td>
                    <td>
                      <span className={`badge ${r.status === "completed" ? "ok" : r.status === "failed" ? "err" : "warn"}`}>
                        <span className={`status-dot ${r.status === "completed" ? "ok" : r.status === "failed" ? "err" : "warn pulse"}`} />
                        {r.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
