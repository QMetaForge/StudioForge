/**
 * Reference sketch: Pixel Agents provider for the Studio Event Protocol.
 *
 * Drop into a pixel-agents fork under providers/studio/. The provider connects
 * to engine/ws_bridge.py (ws://127.0.0.1:8765), receives StudioEvents (replay
 * then live) and maps them to Pixel Agents' AgentEvent model. Pixel Agents
 * knows nothing about LangGraph; the orchestrator knows nothing about the UI.
 *
 * NOTE: written against the HookProvider/AgentEvent shape described in the
 * pixel-agents docs; align field names with the actual interfaces in
 * core/ before building.
 */

interface StudioEvent {
  event_id: string;
  timestamp: string;
  project_id: string;
  scenario_id: string;
  pipeline_id: string;
  agent_id: string;
  type: string;
  payload: Record<string, unknown>;
}

// pipeline -> office area (extend pixel-agents Areas mechanic)
const DEPARTMENT_AREAS: Record<string, string> = {
  concept: "executive_office",
  game_design: "game_design_room",
  art_direction: "art_department",
  development: "engineering",
  marketing: "marketing",
};

// tool -> office prop the character walks to
const TOOL_STATIONS: Record<string, string> = {
  graphify: "library",
  image_generation: "art_studio",
  git: "git_server",
  godot: "workstation",
};

export class StudioProvider /* implements HookProvider */ {
  private ws?: WebSocket;

  constructor(private url = "ws://127.0.0.1:8765",
              private emit: (e: unknown) => void = () => {}) {}

  start(): void {
    this.ws = new WebSocket(this.url);
    this.ws.onmessage = (msg) => {
      const event: StudioEvent = JSON.parse(String(msg.data));
      const mapped = this.map(event);
      if (mapped) this.emit(mapped);
    };
  }

  /** StudioEvent -> Pixel Agents AgentEvent */
  map(e: StudioEvent) {
    const base = {
      agentId: e.agent_id,
      area: DEPARTMENT_AREAS[e.pipeline_id] ?? "office",
      at: e.timestamp,
    };
    switch (e.type) {
      case "agent.spawned":   return { ...base, kind: "spawn" };
      case "agent.assigned":  return { ...base, kind: "moveToDesk" };
      case "agent.started":
      case "agent.thinking":  return { ...base, kind: "working" };
      case "tool.started":    return { ...base, kind: "moveTo",
        target: TOOL_STATIONS[String(e.payload.tool)] ?? "workstation" };
      case "tool.finished":   return { ...base, kind: "moveToDesk" };
      case "agent.waiting":   return { ...base, kind: "waiting" };   // ❓ bubble
      case "agent.failed":
      case "tool.failed":     return { ...base, kind: "error" };     // ⚠️
      case "review.started":  return { ...base, kind: "reviewing" };
      case "review.rejected": return { ...base, kind: "rejected" };  // ❌ back to worker
      case "artifact.approved": return { ...base, kind: "celebrate" }; // ✅
      case "agent.finished":  return { ...base, kind: "idle" };
      case "pipeline.started": return { ...base, kind: "openDepartment" };
      default: return null;   // protocol rule: ignore unknown types
    }
  }
}
