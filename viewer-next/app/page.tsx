"use client";
import { useMemo, useState } from "react";
import { Sim } from "@/lib/sim";
import { useEventStream } from "@/lib/useEventStream";
import OfficeCanvas from "@/components/OfficeCanvas";
import AgentSidebar from "@/components/AgentSidebar";
import EventTicker from "@/components/EventTicker";

export default function Page() {
  const sim = useMemo(() => new Sim(), []);
  const [tick, setTick] = useState(0);
  const { status, recent } = useEventStream((e) => {
    sim.onEvent(e);
    setTick((t) => t + 1);      // canvas has its own RAF; this refreshes React panels
  });

  return (
    <div style={{
      display: "grid", height: "100vh",
      gridTemplateColumns: "1fr 340px",
      gridTemplateRows: "28px 1fr 160px",
      gridTemplateAreas: `"hud hud" "office agents" "ticker agents"`,
    }}>
      <div style={{ gridArea: "hud", padding: "5px 12px", color: "#78909c",
                    borderBottom: "1px solid #1f262d" }}>
        🏢 Studio Office — {status}
      </div>
      <div style={{ gridArea: "office", minWidth: 0, minHeight: 0 }}>
        <OfficeCanvas sim={sim} />
      </div>
      <div style={{ gridArea: "agents", borderLeft: "1px solid #1f262d", minHeight: 0 }}>
        <AgentSidebar sim={sim} tick={tick} />
      </div>
      <div style={{ gridArea: "ticker", borderTop: "1px solid #1f262d", minHeight: 0 }}>
        <EventTicker events={recent} />
      </div>
    </div>
  );
}
