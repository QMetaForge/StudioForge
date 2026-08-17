"use client";
/** Live agent roster: role, state, elapsed, and the streaming "thinking" text
 *  coming from agent.thinking events (partial model output). */

import { AgentEntity, Sim } from "@/lib/sim";

const STATE_LABEL: Record<string, string> = {
  walk: "🚶 идёт", work: "⚙️ работает", idle: "· idle",
  wait: "❓ ждёт человека", fail: "⚠️ ошибка",
};

function AgentRow({ a }: { a: AgentEntity }) {
  const secs = Math.floor((Date.now() - a.stateSince) / 1000);
  return (
    <div style={{ borderBottom: "1px solid #1f262d", padding: "8px 10px" }}>
      <div style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
        <span style={{ fontSize: 18 }}>{a.emoji}</span>
        <b>{a.id}</b>
        <span style={{ color: "#78909c" }}>{STATE_LABEL[a.state] ?? a.state}</span>
        <span style={{ color: "#455a64", marginLeft: "auto" }}>{secs}s · {a.roomId}</span>
      </div>
      {a.thinking && (
        <div style={{
          color: "#9fb3c8", fontSize: 12, marginTop: 4, maxHeight: 72,
          overflow: "hidden", whiteSpace: "pre-wrap", wordBreak: "break-word",
        }}>
          💭 …{a.thinking.slice(-260)}
        </div>
      )}
    </div>
  );
}

export default function AgentSidebar({ sim, tick }: { sim: Sim; tick: number }) {
  void tick; // re-render trigger
  const agents = [...sim.agents.values()];
  return (
    <div style={{ overflowY: "auto", height: "100%" }}>
      <div style={{ padding: "8px 10px", color: "#607d8b", borderBottom: "1px solid #1f262d" }}>
        агенты: {agents.length}
      </div>
      {agents.map((a) => <AgentRow key={a.id} a={a} />)}
    </div>
  );
}
