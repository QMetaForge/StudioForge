"use client";
/** Игрушечный вид: канвас-офис. Основной рабочий экран — дашборд на "/". */

import { useMemo, useState } from "react";
import { Sim } from "@/lib/sim";
import { useEventStream } from "@/lib/useEventStream";
import OfficeCanvas from "@/components/OfficeCanvas";

export default function OfficePage() {
  const sim = useMemo(() => new Sim(), []);
  const [status, setStatus] = useState("connecting…");
  const stream = useEventStream((e) => sim.onEvent(e));
  if (stream.status !== status) setStatus(stream.status);

  return (
    <div style={{ height: "100vh", display: "flex", flexDirection: "column" }}>
      <div style={{ padding: "5px 12px", color: "var(--dim)",
                    borderBottom: "1px solid var(--border)" }}>
        🏢 office (игрушечный вид) — {status} —{" "}
        <a href={`/${typeof window !== "undefined" ? window.location.search : ""}`}>
          ⏵ к дашборду
        </a>
      </div>
      <div style={{ flex: 1, minHeight: 0 }}>
        <OfficeCanvas sim={sim} />
      </div>
    </div>
  );
}
