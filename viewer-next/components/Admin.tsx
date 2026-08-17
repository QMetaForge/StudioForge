"use client";
/** Project administration: create / run / approve / reject / stop from the UI. */

import { useEffect, useState } from "react";
import {
  ProjectStatus, createProject, getProjectFile, getScenarios,
  approveProject, rejectProject, runProject, stopProject,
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
    </div>
  );
}

export function NewProjectModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [scenarios, setScenarios] = useState<string[]>([]);
  const [form, setForm] = useState({ name: "", idea: "", style: "", output: "",
                                     scenario: "product_studio", model: "" });
  const [err, setErr] = useState("");
  useEffect(() => { getScenarios().then(setScenarios).catch(() => null); }, []);

  const field = (k: keyof typeof form) => ({
    value: form[k],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      setForm({ ...form, [k]: e.target.value }),
  });

  const submit = async () => {
    const r = await createProject(form);
    if (r.ok) { onCreated(); onClose(); } else setErr(r.error ?? "ошибка");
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
        <div style={{ display: "flex", gap: 8 }}>
          <select style={{ ...input, width: "50%" }} {...field("scenario")}>
            {scenarios.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <select style={{ ...input, width: "50%" }} {...field("model")}>
            <option value="">модель: default (opus)</option>
            {["fable", "opus", "sonnet", "haiku"].map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </div>
        {err && <div className="ag-failed">{err}</div>}
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button style={btn} onClick={onClose}>отмена</button>
          <button style={{ ...btn, color: "var(--accent)" }} onClick={submit}>создать</button>
        </div>
      </div>
    </div>
  );
}
