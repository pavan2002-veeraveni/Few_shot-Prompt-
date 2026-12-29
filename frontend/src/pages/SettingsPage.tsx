import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { SafeSettings } from "../types";

export function SettingsPage() {
  const [settings, setSettings] = useState<SafeSettings | null>(null);

  useEffect(() => {
    api.getSettings().then(setSettings).catch(() => {});
  }, []);

  return (
    <div>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Configuration</div>
          <h2>Safe Runtime Settings</h2>
          <p className="page-subtitle">
            Read-only view of active provider configuration, runtime guardrail limits, and allowed label classes.
          </p>
        </div>
      </header>

      <div className="alert info">
        <span className="badge info">Secret Hygiene</span>
        <div className="alert-body">
          <span>
            Secrets are read exclusively from backend environment variables and are never persisted in the database or exposed to the browser.
          </span>
        </div>
      </div>

      {settings && (
        <div className="grid-2" style={{ marginBottom: 18 }}>
          <div className="card mb-0">
            <div className="card-header">
              <h3>Provider Configuration</h3>
              <span className={`badge ${settings.openai_configured ? "ok" : "warn"}`}>
                {settings.openai_configured ? "OpenAI Ready" : "Mock Only"}
              </span>
            </div>
            <div className="kv-list">
              <div className="kv-row">
                <span className="kv-key">Default Provider</span>
                <span className="kv-val"><code>{settings.default_provider}</code></span>
              </div>
              <div className="kv-row">
                <span className="kv-key">API Key Env Var</span>
                <span className="kv-val"><code>{settings.openai_api_key_env_name}</code></span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Completion Model</span>
                <span className="kv-val"><code>{settings.openai_model}</code></span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Embedding Model</span>
                <span className="kv-val"><code>{settings.openai_embedding_model}</code></span>
              </div>
            </div>
          </div>

          <div className="card mb-0">
            <div className="card-header">
              <h3>Runtime Guardrail Limits</h3>
              <span className="badge ok">Enforced</span>
            </div>
            <div className="kv-list">
              <div className="kv-row">
                <span className="kv-key">Request Timeout</span>
                <span className="kv-val">{settings.limits.timeout_seconds} s</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Max Retries</span>
                <span className="kv-val">{settings.limits.max_retries}</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Step Limit</span>
                <span className="kv-val">{settings.limits.step_limit}</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Token Budget</span>
                <span className="kv-val">{settings.limits.token_budget.toLocaleString()}</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Max Concurrent Runs</span>
                <span className="kv-val">{settings.limits.max_concurrent_runs}</span>
              </div>
            </div>
          </div>
        </div>
      )}

      {settings && (
        <div className="card">
          <div className="card-header">
            <h3>Allowed Classification Labels</h3>
          </div>
          <div className="pill-list">
            {settings.allowed_labels.map((lbl) => (
              <span key={lbl} className={`badge label-${lbl}`}>{lbl}</span>
            ))}
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Raw API Payload</h3>
            <p className="card-description">Verbatim response from <code>GET /api/settings</code>.</p>
          </div>
        </div>
        <pre>{JSON.stringify(settings, null, 2)}</pre>
      </div>
    </div>
  );
}
