import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { DatasetSummary } from "../types";

export function DatasetsLeakagePage() {
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [report, setReport] = useState<{ clean: boolean; overlap_count: number; overlaps: unknown[] } | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.listDatasets().then((d) => setDatasets(d.datasets)).catch((e: unknown) => {
      setError(e instanceof Error ? e.message : "Failed to load datasets.");
    });
  }, []);

  const runCheck = async () => {
    const ex = datasets.find((d) => d.kind === "exemplar");
    const ts = datasets.find((d) => d.kind === "test");
    if (!ex || !ts) {
      setError("Both an exemplar dataset and a test dataset are required to run the audit.");
      return;
    }
    setError("");
    setChecking(true);
    try {
      const res = await api.checkLeakage(ex.id, ts.id);
      setReport(res);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Leakage audit failed.");
    } finally {
      setChecking(false);
    }
  };

  return (
    <div>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Task 5</div>
          <h2>Datasets &amp; Leakage Audit</h2>
          <p className="page-subtitle">
            Inspect versioned exemplar and held-out test splits and verify zero exact or normalized-hash overlap before evaluating.
          </p>
        </div>
        <button className="btn" onClick={runCheck} disabled={checking}>
          {checking ? "Auditing..." : "Run Train/Test Leakage Audit"}
        </button>
      </header>

      {error && (
        <div className="alert err">
          <span>{error}</span>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Registered Datasets</h3>
            <p className="card-description">Versioned datasets stored in PostgreSQL and seeded safely on startup.</p>
          </div>
          <span className="badge info">{datasets.length} datasets</span>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Kind</th>
                <th>Version</th>
                <th style={{ textAlign: "right" }}>Items</th>
              </tr>
            </thead>
            <tbody>
              {datasets.map((d) => (
                <tr key={d.id}>
                  <td className="cell-text"><strong>{d.name}</strong></td>
                  <td>
                    <span className={`badge ${d.kind === "exemplar" ? "violet" : "info"}`}>{d.kind}</span>
                  </td>
                  <td><code>{d.version}</code></td>
                  <td className="num">{d.item_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {report && (
        <div className="card">
          <div className="card-header">
            <h3>Leakage Audit Report</h3>
            <span className={`badge ${report.clean ? "ok" : "err"}`}>
              <span className={`status-dot ${report.clean ? "ok" : "err"}`} />
              {report.clean ? "Clean · 0 Overlaps" : `${report.overlap_count} Overlaps Detected`}
            </span>
          </div>

          <div className={`alert ${report.clean ? "ok" : "err"}`}>
            <div className="alert-body">
              <span className="alert-title">
                {report.clean
                  ? "No train/test contamination found."
                  : `Warning: ${report.overlap_count} overlapping item(s) detected.`}
              </span>
              <span>
                {report.clean
                  ? "Exemplar and held-out test splits pass exact and normalized-hash separation checks."
                  : "Remove overlapping entries before trusting evaluation metrics."}
              </span>
            </div>
          </div>

          <pre>{JSON.stringify(report, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}
