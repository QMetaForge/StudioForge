"use client";
/** Terminal-style dashboard. Everything is clickable:
 *  pipeline -> filters agents/events; agent -> expanded card with the live
 *  model stream; event -> full JSON. The office toy view lives at /office. */

import { useEffect, useMemo, useReducer, useState } from "react";
import { StudioEvent, ROLE_EMOJI } from "@/lib/protocol";
import { emptyState, applyEvent, PipelineInfo, AgentInfo } from "@/lib/store";
import { useEventStream } from "@/lib/useEventStream";
import { NewProjectModal, ProjectAdmin } from "@/components/Admin";
import { ProjectStatus, getProjects } from "@/lib/api";

const PIPE_GLYPH: Record<string, string> = {
  pending: "○", running: "◐", blocked: "◌", done: "●",
  rejected: "✕", needs_human: "◑",
};
const PIPE_LABEL: Record<string, string> = {
  pending: "в очереди", running: "выполняется", blocked: "заблокирован",
  done: "готов", rejected: "отклонён", needs_human: "ждёт человека",
};
const AGENT_LABEL: Record<string, string> = {
  spawned: "появился", working: "работает", thinking: "думает",
  tool: "инструмент", waiting: "ждёт человека", failed: "ошибка",
  review: "ревью", done: "готов",
};

function ago(since: number) {
  const s = Math.max(0, Math.floor((Date.now() - since) / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m${s % 60}s`;
}

function PipelineRow({ p, sel, onClick }: { p: PipelineInfo; sel: boolean; onClick: () => void }) {
  return (
    <div className={"row" + (sel ? " sel" : "")} onClick={onClick}>
      <span className={"st-" + p.status}>{PIPE_GLYPH[p.status]} </span>
      <b>{p.id}</b>
      <span className="badge"> · {PIPE_LABEL[p.status]}</span>
      {p.artifact && <div className="badge">📄 {p.artifact}</div>}
      {p.files.length > 0 && <div className="badge">🗂 {p.files.length} файл(ов)</div>}
    </div>
  );
}

function AgentCard({ a, open, onClick }: { a: AgentInfo; open: boolean; onClick: () => void }) {
  return (
    <div className={"row" + (open ? " sel" : "")} onClick={onClick}>
      <div style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
        <span>{ROLE_EMOJI[a.id] ?? "🤖"}</span>
        <b>{a.id}</b>
        <span className={"ag-" + a.state}>{AGENT_LABEL[a.state] ?? a.state}</span>
        <span className="badge" style={{ marginLeft: "auto" }}>{ago(a.since)} · {a.pipeline}</span>
      </div>
      <div className="badge" style={{ marginTop: 2 }}>{a.detail}</div>
      {(open || a.state === "thinking") && a.thinking && (
        <div className="thinking-box">💭 {open ? a.thinking : "…" + a.thinking.slice(-220)}</div>
      )}
    </div>
  );
}

const ADMIN_GLYPH: Record<string, string> = {
  new: "○", running: "◐", waiting_gate: "◑", done: "●", failed: "✕", crashed: "✕",
};

export default function Page() {
  // multi-project: one DashboardState per project_id from the merged stream
  const projectsRef = useMemo(() => new Map<string, ReturnType<typeof emptyState>>(), []);
  const [, bump] = useReducer((x: number) => x + 1, 0);
  const [projSel, setProjSel] = useState<string | null>(null);
  const { status } = useEventStream((e: StudioEvent) => {
    const id = e.project_id || "default";
    let st = projectsRef.get(id);
    if (!st) { st = emptyState(); projectsRef.set(id, st); }
    applyEvent(st, e);
    bump();
  });
  const fallback = useMemo(emptyState, []);

  // control plane: registry + live worker states, polled from studiod
  const [admin, setAdmin] = useState<Map<string, ProjectStatus>>(new Map());
  const [showNew, setShowNew] = useState(false);
  const refreshAdmin = () =>
    getProjects().then((list) => setAdmin(new Map(list.map((p) => [p.name, p]))))
      .catch(() => null);
  useEffect(() => {
    refreshAdmin();
    const t = setInterval(refreshAdmin, 3000);
    return () => clearInterval(t);
  }, []);

  const projectIds = [...new Set([...projectsRef.keys(), ...admin.keys()])];
  const activeProject = projSel ?? projectIds[0] ?? null;
  const stateRef = (activeProject && projectsRef.get(activeProject)) || fallback;

  const [pipeSel, setPipeSel] = useState<string | null>(null);
  const [agentSel, setAgentSel] = useState<string | null>(null);
  const [eventSel, setEventSel] = useState<StudioEvent | null>(null);
  const [filter, setFilter] = useState("");

  const pipelines = [...stateRef.pipelines.values()];
  const agents = [...stateRef.agents.values()]
    .filter((a) => !pipeSel || a.pipeline === pipeSel);
  const events = stateRef.events.filter((e) => {
    if (pipeSel && e.pipeline_id !== pipeSel) return false;
    if (!filter) return true;
    const hay = `${e.type} ${e.agent_id} ${JSON.stringify(e.payload)}`.toLowerCase();
    return hay.includes(filter.toLowerCase());
  }).slice(0, 200);

  return (
    <div style={{
      display: "grid", height: "100vh", gap: 8, padding: 8,
      gridTemplateColumns: "230px 1fr 380px",
      gridTemplateRows: "30px 1fr 220px",
      gridTemplateAreas: `"hdr hdr hdr" "pipes agents detail" "pipes events detail"`,
    }}>
      <div style={{ gridArea: "hdr", display: "flex", alignItems: "center", gap: 14, padding: "0 4px" }}>
        <b>⏵ studio</b>
        {projectIds.map((id) => (
          <span key={id}
                onClick={() => { setProjSel(id); setPipeSel(null); setAgentSel(null); setEventSel(null); }}
                style={{ cursor: "pointer", padding: "1px 8px", borderRadius: 4,
                         border: "1px solid var(--border)",
                         color: id === activeProject ? "var(--accent)" : "var(--dim)",
                         background: id === activeProject ? "#152230" : "transparent" }}>
            {ADMIN_GLYPH[admin.get(id)?.status?.state ?? ""] ?? "·"} {id}
          </span>
        ))}
        <span onClick={() => setShowNew(true)}
              style={{ cursor: "pointer", padding: "1px 8px", borderRadius: 4,
                       border: "1px dashed var(--border)", color: "var(--ok)" }}>
          + проект
        </span>
        <span className="badge">{stateRef.scenario || ""}</span>
        <span className="badge">{status}</span>
        {stateRef.finished && <span className="st-done">✔ завершено: {stateRef.finished.join(", ")}</span>}
        <span style={{ marginLeft: "auto" }} className="badge">
          <a href={`/office${typeof window !== "undefined" ? window.location.search : ""}`}>🏢 office view</a>
        </span>
      </div>

      <div className="panel" style={{ gridArea: "pipes" }}>
        <div className="title">PIPELINES — клик = фильтр</div>
        <div className="body">
          <div className={"row" + (pipeSel === null ? " sel" : "")} onClick={() => setPipeSel(null)}>
            ∗ все
          </div>
          {pipelines.map((p) => (
            <PipelineRow key={p.id} p={p} sel={pipeSel === p.id}
                         onClick={() => setPipeSel(pipeSel === p.id ? null : p.id)} />
          ))}
        </div>
      </div>

      <div className="panel" style={{ gridArea: "agents" }}>
        <div className="title">AGENTS — клик = развернуть поток модели</div>
        <div className="body">
          {agents.length === 0 && <div className="row badge">пока пусто — жду событий…</div>}
          {agents.map((a) => (
            <AgentCard key={a.id} a={a} open={agentSel === a.id}
                       onClick={() => setAgentSel(agentSel === a.id ? null : a.id)} />
          ))}
        </div>
      </div>

      <div className="panel" style={{ gridArea: "events" }}>
        <div className="title" style={{ display: "flex", gap: 8, alignItems: "center" }}>
          EVENTS
          <input className="filter" placeholder="фильтр: тип / агент / текст…"
                 value={filter} onChange={(e) => setFilter(e.target.value)} />
        </div>
        <div className="body">
          {events.map((e) => (
            <div key={e.event_id + e.timestamp}
                 className={"row" + (eventSel === e ? " sel" : "")}
                 style={{ padding: "3px 10px" }}
                 onClick={() => setEventSel(eventSel === e ? null : e)}>
              <span className="badge">{e.timestamp.slice(11, 19)}</span>{" "}
              <span style={{ color: "var(--accent)" }}>{e.type}</span>{" "}
              {e.agent_id}
            </div>
          ))}
        </div>
      </div>

      <div className="panel" style={{ gridArea: "detail" }}>
        <div className="title">DETAIL — {eventSel ? "событие" : agentSel ? "агент" : "проект"}</div>
        <div className="body">
          {eventSel ? (
            <pre className="json">{JSON.stringify(eventSel, null, 2)}</pre>
          ) : agentSel && stateRef.agents.get(agentSel) ? (
            <AgentDetail a={stateRef.agents.get(agentSel)!} />
          ) : activeProject && admin.get(activeProject) ? (
            <>
              <ProjectAdmin p={admin.get(activeProject)!} onChanged={refreshAdmin} />
              <ProjectDetail state={stateRef} />
            </>
          ) : (
            <ProjectDetail state={stateRef} />
          )}
        </div>
      </div>
      {showNew && (
        <NewProjectModal onClose={() => setShowNew(false)} onCreated={refreshAdmin} />
      )}
    </div>
  );
}

function AgentDetail({ a }: { a: AgentInfo }) {
  return (
    <div style={{ padding: 10 }}>
      <div style={{ fontSize: 16 }}>{ROLE_EMOJI[a.id] ?? "🤖"} <b>{a.id}</b></div>
      <div className="badge" style={{ margin: "6px 0" }}>
        пайплайн: {a.pipeline} · статус: {AGENT_LABEL[a.state] ?? a.state} ({ago(a.since)})
      </div>
      <div>{a.detail}</div>
      {a.thinking && (
        <div className="thinking-box" style={{ maxHeight: "60vh" }}>💭 {a.thinking}</div>
      )}
    </div>
  );
}

function ProjectDetail({ state }: { state: ReturnType<typeof emptyState> }) {
  return (
    <div style={{ padding: 10 }}>
      <div className="badge">Клик по пайплайну — фильтр; по агенту — его живой поток;
        по событию — полный JSON.</div>
      {state.knowledgeGraph && (
        <div style={{ marginTop: 8 }}>📚 knowledge graph обновлён:<br />
          <span className="badge">{state.knowledgeGraph}</span></div>
      )}
      {state.brief && (
        <pre className="json" style={{ marginTop: 8 }}>{state.brief.slice(0, 1500)}</pre>
      )}
    </div>
  );
}
