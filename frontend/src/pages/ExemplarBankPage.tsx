import { useEffect, useState } from "react";
import { api, downloadAuthenticatedFile } from "../api/client";
import type { ExemplarItem } from "../types";

export function ExemplarBankPage({ canWrite = true }: { canWrite?: boolean }) {
  const [items, setItems] = useState<ExemplarItem[]>([]);
  const [inputText, setInputText] = useState("");
  const [label, setLabel] = useState("billing");
  const [licence, setLicence] = useState("CC0-1.0");
  const [msg, setMsg] = useState("");
  const [msgKind, setMsgKind] = useState<"ok" | "err">("ok");

  const load = () =>
    api
      .listExemplars()
      .then((r) => setItems(r.items))
      .catch((e) => {
        setMsgKind("err");
        setMsg(e.message);
      });

  useEffect(() => {
    load();
  }, []);

  const add = async () => {
    setMsg("");
    try {
      await api.createExemplar({ input_text: inputText, expected_label: label, licence });
      setInputText("");
      setMsgKind("ok");
      setMsg("Exemplar added to the curated bank.");
      load();
    } catch (e: unknown) {
      setMsgKind("err");
      setMsg(e instanceof Error ? e.message : "Failed to add exemplar.");
    }
  };

  const handleExport = () => {
    downloadAuthenticatedFile("/exemplars/export", "exemplars.jsonl").catch((e: unknown) => {
      setMsgKind("err");
      setMsg(e instanceof Error ? e.message : "Export failed.");
    });
  };

  return (
    <div>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Task 1</div>
          <h2>Exemplar Bank</h2>
          <p className="page-subtitle">
            Curate clean, licence-safe few-shot exemplars with validated labels for static and dynamic retrieval experiments.
          </p>
        </div>
        <button className="btn secondary" onClick={handleExport}>
          Export JSONL
        </button>
      </header>

      {!canWrite && (
        <div className="alert info">
          <span className="badge role-viewer">viewer</span>
          <span>Read-only access: adding or deleting exemplars requires the <code>exemplars:write</code> permission (researcher or admin).</span>
        </div>
      )}

      {canWrite && (
        <div className="card">
          <div className="card-header">
            <div>
              <h3>Add Curated Exemplar</h3>
              <p className="card-description">New entries are hashed for deduplication and validated against allowed ticket classes.</p>
            </div>
          </div>

          <label>
            Input Ticket Text
            <textarea
              rows={2}
              placeholder="e.g., I was charged twice on my Visa statement for the same monthly invoice."
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
            />
          </label>

          <div className="grid-2" style={{ marginTop: 14 }}>
            <label>
              Expected Label
              <select value={label} onChange={(e) => setLabel(e.target.value)}>
                <option value="billing">billing</option>
                <option value="technical">technical</option>
                <option value="account">account</option>
                <option value="shipping">shipping</option>
              </select>
            </label>
            <label>
              Licence
              <input value={licence} onChange={(e) => setLicence(e.target.value)} placeholder="CC0-1.0" />
            </label>
          </div>

          <div className="btn-row">
            <button className="btn" onClick={add} disabled={!inputText.trim()}>
              Add Exemplar
            </button>
            <button className="btn secondary" onClick={handleExport}>
              Download JSONL Backup
            </button>
          </div>

          {msg && (
            <div className={`alert inline-feedback ${msgKind}`}>
              <span>{msg}</span>
            </div>
          )}
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Curated Bank</h3>
            <p className="card-description">Color-coded by class label for quick balance and quality review.</p>
          </div>
          <span className="badge info">{items.length} exemplars</span>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Label</th>
                <th>Input Text</th>
                <th>Licence</th>
                {canWrite && <th style={{ width: 96 }}>Action</th>}
              </tr>
            </thead>
            <tbody>
              {items.map((it) => (
                <tr key={it.id}>
                  <td>
                    <span className={`badge label-${it.expected_label}`}>{it.expected_label}</span>
                  </td>
                  <td className="cell-text">{it.input_text}</td>
                  <td>
                    <span className="badge">{it.licence}</span>
                  </td>
                  {canWrite && (
                    <td>
                      <button
                        className="btn danger sm"
                        onClick={() => api.deleteExemplar(it.id).then(load)}
                      >
                        Delete
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
