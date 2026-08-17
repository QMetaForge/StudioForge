"use client";
import { StudioEvent } from "@/lib/protocol";

export default function EventTicker({ events }: { events: StudioEvent[] }) {
  return (
    <div style={{ overflowY: "auto", height: "100%", fontSize: 12 }}>
      {events.map((e) => (
        <div key={e.event_id + e.timestamp} style={{ padding: "2px 10px", color: "#78909c" }}>
          <span style={{ color: "#455a64" }}>{e.timestamp.slice(11, 19)}</span>{" "}
          <span style={{ color: "#9fb3c8" }}>{e.type}</span>{" "}
          {e.agent_id}{" "}
          <span style={{ color: "#546e7a" }}>
            {String(e.payload.tool ?? e.payload.artifact ?? "")}
          </span>
        </div>
      ))}
    </div>
  );
}
