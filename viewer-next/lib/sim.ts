/** World model + simulation. WORLD UNITS (tiles), y-down, origin top-left.
 *  Renderer-agnostic: no DOM, no pixels — the same Sim drives Canvas 2D today
 *  and three.js later (world (x,y) -> XZ plane, OrthographicCamera). */

import { ROLE_EMOJI, TOOL_STATION, StudioEvent } from "./protocol";

export interface Vec { x: number; y: number }
export interface Room {
  id: string; x: number; y: number; w: number; h: number;
  active: boolean; done: boolean; desks: number;
}
export interface Station { x: number; y: number; label: string }

export type AgentState = "walk" | "work" | "idle" | "wait" | "fail";

export class AgentEntity {
  id: string; emoji: string; roomId: string;
  desk: Vec; pos: Vec; target: Vec;
  state: AgentState = "walk"; nextState: AgentState = "idle";
  bubble = ""; bubbleUntil = 0;
  thinking = "";                   // live text from agent.thinking stream
  stateSince = Date.now();

  constructor(id: string, room: Room, worldH: number) {
    this.id = id;
    this.emoji = ROLE_EMOJI[id] ?? "🤖";
    this.roomId = room.id;
    const slot = room.desks++;
    this.desk = { x: room.x + 2 + (slot % 3) * 3, y: room.y + 2 + Math.floor(slot / 3) * 3 };
    this.pos = { x: room.x + room.w / 2, y: worldH - 1 };
    this.target = { ...this.desk };
  }
  goto(p: Vec, next: AgentState = "work") {
    this.target = { x: p.x, y: p.y };
    this.state = "walk"; this.nextState = next; this.stateSince = Date.now();
  }
  say(s: string, ms = 4000) { this.bubble = s; this.bubbleUntil = performance.now() + ms; }
  update(dt: number) {
    const dx = this.target.x - this.pos.x, dy = this.target.y - this.pos.y;
    const d = Math.hypot(dx, dy);
    if (d > 0.05) {
      const v = (6 * dt) / Math.max(d, 1e-6);
      this.pos.x += dx * Math.min(1, v);
      this.pos.y += dy * Math.min(1, v);
    } else if (this.state === "walk") {
      this.state = this.nextState; this.stateSince = Date.now();
    }
    if (this.bubble && performance.now() > this.bubbleUntil) this.bubble = "";
  }
}

export class Sim {
  readonly size = { w: 44, h: 26 };
  rooms = new Map<string, Room>();
  stations: Record<string, Station> = {
    library:     { x: 4,  y: 22, label: "📚 Library (graphify)" },
    workstation: { x: 16, y: 22, label: "🖥 Build rig (verify)" },
    media_desk:  { x: 28, y: 22, label: "🎥 Media station" },
  };
  agents = new Map<string, AgentEntity>();
  t = 0;
  private slots: Array<{ x: number; y: number; w: number; h: number }> = [];

  constructor() {
    for (let r = 0; r < 2; r++)
      for (let c = 0; c < 4; c++)
        this.slots.push({ x: 1 + c * 11, y: 1 + r * 10, w: 10, h: 8 });
  }

  room(id: string): Room {
    let room = this.rooms.get(id);
    if (!room) {
      const slot = this.slots[this.rooms.size % this.slots.length];
      room = { id, ...slot, active: false, done: false, desks: 0 };
      this.rooms.set(id, room);
    }
    return room;
  }

  agent(id: string, roomId: string): AgentEntity {
    let a = this.agents.get(id);
    if (!a) {
      a = new AgentEntity(id, this.room(roomId || "office"), this.size.h);
      this.agents.set(id, a);
    }
    return a;
  }

  onEvent(e: StudioEvent) {
    const p = e.pipeline_id || "office";
    switch (e.type) {
      case "pipeline.started": this.room(p).active = true; break;
      case "pipeline.finished": {
        const r = this.room(p); r.active = false;
        r.done = e.payload.status !== "rejected"; break;
      }
      case "agent.spawned": this.agent(e.agent_id, p); break;
      case "agent.assigned": { const a = this.agent(e.agent_id, p); a.goto(a.desk, "idle"); break; }
      case "agent.started": { const a = this.agent(e.agent_id, p); a.goto(a.desk, "work"); break; }
      case "agent.thinking": {
        const a = this.agent(e.agent_id, p);
        a.goto(a.desk, "work");
        const text = (e.payload.text as string) ?? "";
        if (text) a.thinking = text;
        break;
      }
      case "tool.started": {
        const a = this.agent(e.agent_id, p);
        const st = this.stations[TOOL_STATION[e.payload.tool as string] ?? "workstation"];
        a.goto(st, "work"); a.say("🔧 " + (e.payload.tool ?? "tool")); break;
      }
      case "tool.finished": { const a = this.agent(e.agent_id, p); a.goto(a.desk, "idle"); break; }
      case "tool.failed": { const a = this.agent(e.agent_id, p); a.state = "fail"; a.say("⚠️"); break; }
      case "agent.waiting": { const a = this.agent(e.agent_id, p); a.state = "wait"; a.say("❓ нужен человек", 99999); break; }
      case "review.started": { const a = this.agent(e.agent_id, p); a.goto(a.desk, "work"); a.say("🔎 review"); break; }
      case "review.approved": { const a = this.agent(e.agent_id, p); a.say("✅"); break; }
      case "review.rejected": { const a = this.agent(e.agent_id, p); a.say("❌ доработать"); break; }
      case "artifact.approved": { this.agents.get(e.agent_id)?.say("✅ " + (e.payload.artifact ?? "")); break; }
      case "agent.failed": { const a = this.agent(e.agent_id, p); a.state = "fail"; a.say("⚠️"); break; }
      case "agent.finished": { const a = this.agent(e.agent_id, p); a.state = "idle"; a.thinking = ""; break; }
    }
  }

  update(dt: number) {
    this.t += dt;
    for (const a of this.agents.values()) a.update(dt);
  }
}
