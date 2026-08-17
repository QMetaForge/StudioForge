"use client";
/** Project administration: create / run / approve / reject / stop from the UI. */

import { useEffect, useState } from "react";
import {
  ProjectStatus, ProjectReport, createProject, getProjectFile, getReport,
  getScenarios, approveProject, rejectProject, runProject, stopProject,
} from "@/lib/api";

const btn: React.CSSProperties = {
  background: "#152230", border: "1px solid var(--border)", borderRadius: 4,
  color: "var(--fg)", font: "inherit", padding: "4px 10px", cursor: "pointer",
};

export function ProjectAdmin({ p, onChanged }: { p: ProjectStatus; onChanged: () => void }) {
  const st = p.status?.state ?? "new";
  const [artifact, setArtifact] = useState<{ path: string; content: string } | null>(null);
  const gates = p.status?.gates ?? [];

  useEffect(() => {
    setArtifact(null);
    const g = gates[0] as { artifact?: string } | undefined;
    if (st === "waiting_gate" && g?.artifact) {
      const path = `artifacts/${g.artifact}.md`;
      getProjectFile(p.name, path).then((r) =>
        r.ok ? setArtifact({ path, content: r.content }) : null);
    }
  }, [p.name, st]);   // eslint-disable-line react-hooks/exhaustive-deps

  const act = (fn: () => Promise<unknown>) => () => fn().then(onChanged);

  const [report, setReport] = useState<ProjectReport | null>(null);
  const [view, setView] = useState<{ path: string; content: string } | null>(null);
  useEffect(() => {
    getReport(p.name).then(setReport).catch(() => setReport(null));
  }, [p.name, st]);
  const openFile = (path: string) =>
    getProjectFile(p.name, path).then((r) =>
      r.ok ? setView({ path, content: r.content }) : null);

  return (
    <div style={{ padding: 10, display: "flex", flexDirection: "column", gap: 8 }}>
      <div><b>{p.name}</b> <span className="badge">· {p.scenario} · {st}</span></div>
      <div className="badge">{p.home}</div>
      {p.run_opts && (
        <div className="badge">
          llm: {p.run_opts.llm ?? "auto"} · model: {p.run_opts.model ?? "default"}
          {p.run_opts.yes ? " · автопилот" : ""}
        </div>
      )}
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {(st === "new" || st === "done" || st === "crashed" || st === "failed") && (
          <>
            <button style={btn} onClick={act(() => runProject(p.name, { llm: "claude-code", yes: true }))}>
              ▶ запуск (автопилот)
            </button>
            <button style={btn} onClick={act(() => runProject(p.name, { llm: "claude-code" }))}>
              ▶ запуск (с гейтами)
            </button>
            <button style={btn} onClick={act(() => runProject(p.name, { llm: "stub", yes: true }))}>
              ▶ stub-проба
            </button>
          </>
        )}
        {st === "waiting_gate" && (
          <>
            <button style={{ ...btn, color: "var(--ok)" }} onClick={act(() => approveProject(p.name))}>
              ✔ approve
            </button>
            <button style={{ ...btn, color: "var(--err)" }} onClick={act(() => rejectProject(p.name))}>
              ✕ reject
            </button>
          </>
        )}
        {st === "running" && (
          <button style={{ ...btn, color: "var(--warn)" }} onClick={act(() => stopProject(p.name))}>
            ⏹ остановить (checkpoint цел)
          </button>
        )}
      </div>
      {st === "waiting_gate" && gates.map((g, i) => (
        <div key={i} className="badge">
          ◑ {String((g as Record<string, unknown>).pipeline)} — {String((g as Record<string, unknown>).reason)}
        </div>
      ))}
      {p.status?.error && <div className="ag-failed">✕ {p.status.error}</div>}
      {artifact && (
        <div>
          <div className="badge" style={{ margin: "4px 0" }}>📄 {artifact.path} (на утверждении):</div>
          <pre className="json" style={{ maxHeight: "45vh", overflowY: "auto",
                                         border: "1px solid var(--border)", borderRadius: 4 }}>
            {artifact.content}
          </pre>
        </div>
      )}

      {report?.agents && report.agents.length > 0 && (
        <div>
          <div className="badge">ОТЧЁТ — агентов работало: {report.agents.length}</div>
          <div className="badge" style={{ marginTop: 2 }}>
            {report.agents.map((a) => `${a.id} (${a.events})`).join(" · ")}
          </div>
          {report.knowledge && (
            <div className="badge" style={{ marginTop: 2 }}>
              📚 knowledge graph: {report.knowledge.nodes} узлов / {report.knowledge.edges} рёбер
              — open {report.knowledge.html}
            </div>
          )}
        </div>
      )}

      {report?.artifacts && report.artifacts.length > 0 && (
        <div>
          <div className="badge" style={{ margin: "4px 0" }}>АРТЕФАКТЫ — клик = открыть:</div>
          {report.artifacts.map((a) => (
            <div key={a.key} className="row" style={{ padding: "3px 6px" }}
                 onClick={() => openFile(a.path)}>
              <span className={a.status === "approved" ? "ag-done" : "ag-waiting"}>
                {a.status === "approved" ? "●" : "◑"}
              </span>{" "}
              {a.key} <span className="badge">· {a.by} · v{a.versions}
              {a.reviewed_by ? ` · ревью: ${a.reviewed_by}` : ""}</span>
            </div>
          ))}
        </div>
      )}

      {report?.workspace && report.workspace.length > 0 && (
        <div>
          <div className="badge" style={{ margin: "4px 0" }}>
            WORKSPACE — {report.workspace.length} файлов, клик = открыть:
          </div>
          <div style={{ maxHeight: 140, overflowY: "auto" }}>
            {report.workspace.map((f) => (
              <div key={f} className="row" style={{ padding: "1px 6px" }}
                   onClick={() => openFile(`workspace/${f}`)}>
                <span className="badge">{f}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {view && (
        <div>
          <div className="badge" style={{ margin: "4px 0", display: "flex" }}>
            📄 {view.path}
            <span style={{ marginLeft: "auto", cursor: "pointer" }}
                  onClick={() => setView(null)}>✕ закрыть</span>
          </div>
          <pre className="json" style={{ maxHeight: "40vh", overflowY: "auto",
                                         border: "1px solid var(--border)", borderRadius: 4 }}>
            {view.content}
          </pre>
        </div>
      )}
    </div>
  );
}

export function NewProjectModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [scenarios, setScenarios] = useState<Array<{ name: string; description: string }>>([]);
  const [form, setForm] = useState({ name: "", idea: "", style: "", output: "",
                                     scenario: "product_studio", model: "" });
  const [autorun, setAutorun] = useState("gated");   // none | stub | gated | auto
  const [err, setErr] = useState("");
  useEffect(() => { getScenarios().then(setScenarios).catch(() => null); }, []);

  const field = (k: keyof typeof form) => ({
    value: form[k],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      setForm({ ...form, [k]: e.target.value }),
  });

  const submit = async () => {
    const r = await createProject(form);
    if (!r.ok) { setErr(r.error ?? "ошибка"); return; }
    if (autorun === "stub") await runProject(form.name, { llm: "stub", yes: true });
    if (autorun === "gated") await runProject(form.name, { llm: "claude-code" });
    if (autorun === "auto") await runProject(form.name, { llm: "claude-code", yes: true });
    onCreated(); onClose();
  };

  const input: React.CSSProperties = {
    background: "#0d1319", border: "1px solid var(--border)", borderRadius: 4,
    color: "var(--fg)", font: "inherit", padding: "6px 8px", width: "100%",
  };

  return (
    <div style={{ position: "fixed", inset: 0, background: "#000a", display: "flex",
                  alignItems: "center", justifyContent: "center", zIndex: 10 }}
         onClick={onClose}>
      <div className="panel" style={{ width: 520, padding: 14, gap: 8 }}
           onClick={(e) => e.stopPropagation()}>
        <b>Новый проект</b>
        <input style={input} placeholder="имя (латиницей: my-game)" {...field("name")} />
        <textarea style={{ ...input, height: 90 }}
                  placeholder="идея продукта — станет брифом для всех агентов" {...field("idea")} />
        <input style={input} placeholder="стиль/референсы (опционально)" {...field("style")} />
        <input style={input} placeholder="папка проекта (по умолчанию ~/StudioProjects/<имя>)" {...field("output")} />
        <div className="badge">
          {scenarios.find((s) => s.name === form.scenario)?.description ?? ""}
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <select style={{ ...input, width: "50%" }} {...field("scenario")}>
            {scenarios.map((s) => (
              <option key={s.name} value={s.name} title={s.description}>
                {s.name === "product_studio" ? "🏭 продукт под ключ" :
                 s.name === "concept_docs" ? "📄 только концепт-документы" : s.name}
              </option>
            ))}
          </select>
          <select style={{ ...input, width: "50%" }} {...field("model")}>
            <option value="">модель: default (opus)</option>
            {["fable", "opus", "sonnet", "haiku"].map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </div>
        <select style={input} value={autorun} onChange={(e) => setAutorun(e.target.value)}>
          <option value="gated">создать и запустить — с гейтами (рекомендуется)</option>
          <option value="auto">создать и запустить — автопилот до финала</option>
          <option value="stub">создать и запустить — stub-проба (бесплатно)</option>
          <option value="none">только создать</option>
        </select>
        {err && <div className="ag-failed">{err}</div>}
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button style={btn} onClick={onClose}>отмена</button>
          <button style={{ ...btn, color: "var(--accent)" }} onClick={submit}>создать</button>
        </div>
      </div>
    </div>
  );
}
