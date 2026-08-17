/** Dashboard state: a pure reducer over Studio events.
 *  Everything the UI shows is derived from the event stream — replayable. */

import { StudioEvent } from "./protocol";

export type PipelineStatus =
  | "pending" | "running" | "blocked" | "done" | "rejected" | "needs_human";

export interface PipelineInfo {
  id: string;
  status: PipelineStatus;
  agents: Set<string>;
  artifact?: string;
  files: string[];
  startedAt?: string;
  finishedAt?: string;
}

export interface AgentInfo {
  id: string;
  pipeline: string;
  state: string;            // spawned|working|thinking|tool|waiting|failed|review|done
  detail: string;           // human explanation of current activity
  thinking: string;         // latest partial model output
  since: number;            // ms epoch of last state change
  events: number;
}

export interface DashboardState {
  project: string;
  scenario: string;
  brief: string;
  pipelines: Map<string, PipelineInfo>;
  agents: Map<string, AgentInfo>;
  events: StudioEvent[];    // newest first
  knowledgeGraph?: string;
  finished?: string[];      // approved list when project.finished arrives
}

export function emptyState(): DashboardState {
  return { project: "", scenario: "", brief: "",
           pipelines: new Map(), agents: new Map(), events: [] };
}

function pipe(s: DashboardState, id: string): PipelineInfo {
  let p = s.pipelines.get(id);
  if (!p) { p = { id, status: "pending", agents: new Set(), files: [] }; s.pipelines.set(id, p); }
  return p;
}

function agent(s: DashboardState, id: string, pipeline: string): AgentInfo {
  let a = s.agents.get(id);
  if (!a) {
    a = { id, pipeline, state: "spawned", detail: "", thinking: "", since: Date.now(), events: 0 };
    s.agents.set(id, a);
  }
  if (pipeline) a.pipeline = pipeline;
  return a;
}

function setState(a: AgentInfo, state: string, detail = "") {
  if (a.state !== state) a.since = Date.now();
  a.state = state;
  if (detail) a.detail = detail;
}

/** Mutates state in place; caller bumps a version counter for React. */
export function applyEvent(s: DashboardState, e: StudioEvent) {
  s.events.unshift(e);
  if (s.events.length > 500) s.events.pop();

  const p = e.pipeline_id;
  const payload = e.payload as Record<string, any>;

  switch (e.type) {
    case "project.started":
      s.project = e.project_id; s.scenario = e.scenario_id;
      s.brief = String(payload.brief ?? ""); break;
    case "project.finished":
      s.finished = (payload.approved as string[]) ?? []; break;

    case "pipeline.started": {
      const pi = pipe(s, p); pi.status = "running"; pi.startedAt = e.timestamp; break;
    }
    case "pipeline.blocked": pipe(s, p).status = "blocked"; break;
    case "pipeline.finished": {
      const pi = pipe(s, p);
      pi.status = payload.status === "rejected" ? "rejected" : "done";
      pi.finishedAt = e.timestamp; break;
    }

    case "agent.spawned": {
      pipe(s, p).agents.add(e.agent_id);
      setState(agent(s, e.agent_id, p), "spawned", "вышел на смену"); break;
    }
    case "agent.assigned":
      setState(agent(s, e.agent_id, p), "working",
               `назначен в «${payload.department ?? p}»`); break;
    case "agent.started":
      setState(agent(s, e.agent_id, p), "working", "готовит результат"); break;
    case "agent.thinking": {
      const a = agent(s, e.agent_id, p);
      setState(a, "thinking", "генерирует текст (стрим модели ниже)");
      const t = String(payload.text ?? "");
      if (t) a.thinking = t;
      break;
    }
    case "tool.started":
      setState(agent(s, e.agent_id, p), "tool",
               `запустил ${payload.tool}` +
               (payload.command ? `: ${payload.command}` : "")); break;
    case "tool.finished":
      setState(agent(s, e.agent_id, p), "working",
               `${payload.tool}: успешно`); break;
    case "tool.failed":
      setState(agent(s, e.agent_id, p), "failed",
               `${payload.tool} упал: ${String(payload.error ?? "").slice(0, 160)}`); break;
    case "agent.waiting": {
      setState(agent(s, e.agent_id, p), "waiting",
               String(payload.reason ?? "ждёт решения человека"));
      pipe(s, p).status = "needs_human"; break;
    }
    case "agent.failed":
      setState(agent(s, e.agent_id, p), "failed",
               String(payload.error ?? "ошибка")); break;
    case "agent.finished":
      setState(agent(s, e.agent_id, p), "done", "закончил работу"); break;

    case "review.started":
      setState(agent(s, e.agent_id, p), "review",
               `ревьюит ${payload.artifact ?? p}`); break;
    case "review.approved":
      setState(agent(s, e.agent_id, p), "done",
               `одобрил ${payload.artifact ?? p}`); break;
    case "review.rejected":
      setState(agent(s, e.agent_id, p), "working",
               `вернул на доработку: ${payload.artifact ?? p}`); break;

    case "artifact.created":
    case "artifact.updated": {
      const pi = pipe(s, p);
      pi.artifact = String(payload.artifact ?? "");
      const files = (payload.files as string[]) ?? [];
      for (const f of files) if (!pi.files.includes(f)) pi.files.push(f);
      break;
    }
    case "artifact.approved": pipe(s, p).artifact = String(payload.artifact ?? ""); break;

    case "knowledge.indexed": s.knowledgeGraph = String(payload.graph ?? ""); break;
  }
}
