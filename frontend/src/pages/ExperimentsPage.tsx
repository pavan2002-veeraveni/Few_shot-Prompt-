import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { DatasetSummary } from "../types";

const TASK_GUIDES = [
  {
    id: "static_vs_dynamic",
    tag: "Task 2",
    title: "Static vs Dynamic",
    desc: "Compares a fixed exemplar set against similarity-selected dynamic shots per query.",
  },
  {
    id: "shot_curve",
    tag: "Task 3",
    title: "Shot Curve (0–8)",
    desc: "Evaluates 0, 1, 3, 5, and 8 shots across all 50 held-out items and plots accuracy.",
  },
  {
    id: "order_effects",
    tag: "Task 4",
    title: "Order Effects",
    desc: "Measures sensitivity across original, reversed, and deterministically shuffled shot orders.",
  },
  {
    id: "leakage_check",
    tag: "Task 5",
    title: "Leakage Check",
    desc: "Audits exact and normalized text hashes between exemplar bank and held-out test set.",
  },
];

export function ExperimentsPage({ onSelectRun }: { onSelectRun: (id: string) => void }) {
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [taskType, setTaskType] = useState("static_vs_dynamic");
  const [providerMode, setProviderMode] = useState("mock");
  const [seed, setSeed] = useState(42);
  const [statusMsg, setStatusMsg] = useState("");
  const [statusKind, setStatusKind] = useState<"ok" | "err">("ok");
  const [launching, setLaunching] = useState(false);

  useEffect(() => {
    api.listDatasets().then((d) => setDatasets(d.datasets)).catch(() => {});
  }, []);

  const launch = async () => {
    const ex = datasets.find((d) => d.kind === "exemplar");
    const ts = datasets.find((d) => d.kind === "test");
    if (!ex || !ts) {
      setStatusKind("err");
      setStatusMsg("Missing exemplar or test dataset.");
      return;
    }
    setLaunching(true);
    try {
      const res = await api.createExperiment({
        task_type: taskType,
        exemplar_dataset_id: ex.id,
        test_dataset_id: ts.id,
        provider_mode: providerMode,
        seed,
      });
      setStatusKind("ok");
      setStatusMsg(`Queued run ${res.id}`);
      onSelectRun(res.id);
    } catch (e: unknown) {
      setStatusKind("err");
      setStatusMsg(e instanceof Error ? e.message : "Failed to launch experiment.");
    } finally {
      setLaunching(false);
    }
  };

  return (
    <div>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Tasks 2–5</div>
          <h2>Launch Experiment</h2>
          <p className="page-subtitle">
            Configure an assessment task, pick your provider mode and seed for reproducibility, and jump straight to live results.
          </p>
        </div>
      </header>

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Experiment Configuration</h3>
            <p className="card-description">All runs enforce step limits, timeouts, retries, token budgets, and output validation.</p>
          </div>
        </div>

        <div className="grid-3">
          <label>
            Assessment Task
            <select value={taskType} onChange={(e) => setTaskType(e.target.value)}>
              <option value="static_vs_dynamic">Task 2: Static vs Dynamic</option>
              <option value="shot_curve">Task 3: Shot Curve (0/1/3/5/8 on 50 items)</option>
              <option value="order_effects">Task 4: Order Effects (Original/Reversed/Shuffled)</option>
              <option value="leakage_check">Task 5: Leakage Check</option>
            </select>
            <span className="field-hint">Select which evaluation benchmark to run.</span>
          </label>

          <label>
            Provider Mode
            <select value={providerMode} onChange={(e) => setProviderMode(e.target.value)}>
              <option value="mock">Deterministic Mock (no API key)</option>
              <option value="openai">OpenAI (env OPENAI_API_KEY)</option>
            </select>
            <span className="field-hint">OpenAI requires backend env key.</span>
          </label>

          <label>
            Reproducibility Seed
            <input type="number" value={seed} onChange={(e) => setSeed(Number(e.target.value))} />
            <span className="field-hint">Controls shuffle &amp; selection determinism.</span>
          </label>
        </div>

        <div className="btn-row">
          <button className="btn" onClick={launch} disabled={launching}>
            {launching ? "Launching..." : "Run Experiment"}
          </button>
        </div>

        {statusMsg && (
          <div className={`alert inline-feedback ${statusKind}`}>
            <span>{statusMsg}</span>
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Task Reference Guide</h3>
            <p className="card-description">Click any card to select that task above.</p>
          </div>
        </div>
        <div className="task-guide-grid">
          {TASK_GUIDES.map((g) => (
            <div
              key={g.id}
              className={`task-guide-item ${taskType === g.id ? "selected" : ""}`}
              role="button"
              tabIndex={0}
              onClick={() => setTaskType(g.id)}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setTaskType(g.id)}
              style={{ cursor: "pointer" }}
            >
              <span className={`badge ${taskType === g.id ? "info" : ""}`}>{g.tag}</span>
              <h4>{g.title}</h4>
              <p>{g.desc}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
