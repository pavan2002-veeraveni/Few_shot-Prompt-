import { useEffect, useState } from "react";
import { api } from "../api/client";

export function ResultsTracesPage({ runId }: { runId: string | null }) {
  const [run, setRun] = useState<Record<string, unknown> | null>(null);
  const [traces, setTraces] = useState<Array<Record<string, unknown>>>([]);
  const [pollError, setPollError] = useState<string>("");

  useEffect(() => {
    setRun(null);
    setTraces([]);
    setPollError("");
    if (!runId) return;

    let cancelled = false;
    let timer: ReturnType<typeof setInterval> | null = null;

    const poll = () => {
      api
        .getExperiment(runId)
        .then((data) => {
          if (cancelled) return;
          setRun(data);
          setPollError("");
          const st = String(data?.status || "");
          if (st === "completed" || st === "failed" || st === "cancelled") {
            if (timer) {
              clearInterval(timer);
              timer = null;
            }
          }
        })
        .catch((e: unknown) => {
          if (!cancelled) setPollError(e instanceof Error ? e.message : "Failed to load run.");
        });
      api
        .getExperimentTraces(runId)
        .then((t) => {
          if (!cancelled) setTraces(t.events);
        })
        .catch(() => {});
    };

    poll();
    timer = setInterval(poll, 1500);
    return () => {
      cancelled = true;
      if (timer) clearInterval(timer);
    };
  }, [runId]);

  if (!runId) {
    return (
      <div>
        <header className="page-header">
          <div>
            <div className="page-eyebrow">Observability</div>
            <h2>Results &amp; Structured Traces</h2>
          </div>
        </header>
        <div className="card">
          <div className="empty-state">
            <div className="empty-state-icon" aria-hidden="true">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                <path d="M3 3v18h18M7 14l4-4 4 4 5-6" />
              </svg>
            </div>
            <h3>No experiment selected</h3>
            <p>Select a recent run from Overview or launch a new run from Experiments to inspect metrics, charts, and trace events.</p>
          </div>
        </div>
      </div>
    );
  }

  const status = String(run?.status || "loading");
  const statusTone = status === "completed" ? "ok" : status === "failed" ? "err" : "warn";
  const artifacts = Array.isArray(run?.artifacts) ? (run.artifacts as Array<{ name: string }>) : [];
  const hasChart = artifacts.some((a) => a.name === "shot_curve.png");

  return (
    <div>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Observability</div>
          <h2>Results &amp; Structured Traces</h2>
          <p className="page-subtitle">
            Live status, summary output, downloadable artifacts, and per-step execution traces for run <code>{runId}</code>.
          </p>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {(status === "running" || status === "queued") && (
            <button
              className="btn danger sm"
              onClick={() => api.cancelExperiment(runId).catch(() => {})}
            >
              Cancel Run
            </button>
          )}
          <span className={`badge ${statusTone}`}>
            <span className={`status-dot ${statusTone} ${status === "running" || status === "queued" ? "pulse" : ""}`} />
            {status}
          </span>
        </div>
      </header>

      {pollError && (
        <div className="alert err">
          <span>{pollError}</span>
        </div>
      )}

      {status === "failed" && (
        <div className="alert err">
          <div className="alert-body">
            <span className="alert-title">Run failed: {String(run?.error_code || "ERROR")}</span>
            <span>{String(run?.error_message || "Inspect summary and traces below for details.")}</span>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Run Summary</h3>
            <p className="card-description">Structured metrics returned by the backend evaluation runner.</p>
          </div>
          {artifacts.length > 0 && (
            <div className="btn-row" style={{ marginTop: 0 }}>
              {artifacts.map((a) => (
                <a
                  key={a.name}
                  className="btn secondary sm"
                  href={`/api/experiments/${runId}/artifacts/${a.name}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  Download {a.name}
                </a>
              ))}
            </div>
          )}
        </div>

        {hasChart && (
          <div className="chart-preview">
            <img src={`/api/experiments/${runId}/artifacts/shot_curve.png`} alt="Few-shot accuracy curve" />
          </div>
        )}

        <pre>{JSON.stringify(run?.summary || {}, null, 2)}</pre>
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Trace Events</h3>
            <p className="card-description">Showing up to the first 50 recorded guardrail and execution events.</p>
          </div>
          <span className="badge info">{traces.length} events</span>
        </div>

        {traces.length === 0 ? (
          <div className="empty-state">
            <p>Waiting for trace events…</p>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th style={{ width: 64 }}>#</th>
                  <th>Event</th>
                  <th style={{ textAlign: "right", width: 130 }}>Duration (ms)</th>
                  <th>Attributes</th>
                </tr>
              </thead>
              <tbody>
                {traces.slice(0, 50).map((t, idx) => (
                  <tr key={idx}>
                    <td className="num" style={{ textAlign: "left" }}>{String(t.sequence)}</td>
                    <td><code>{String(t.event_type)}</code></td>
                    <td className="num">
                      {t.duration_ms != null ? Number(t.duration_ms).toFixed(2) : "—"}
                    </td>
                    <td className="cell-attrs"><code>{JSON.stringify(t.attributes)}</code></td>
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
