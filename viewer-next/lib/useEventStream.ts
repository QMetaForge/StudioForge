"use client";
/** WebSocket hook: connects to engine/ws_bridge.py, gets full replay then
 *  live events, auto-reconnects. URL from ?ws= query or default. */

import { useEffect, useRef, useState } from "react";
import { parseEvent, StudioEvent } from "./protocol";

export function useEventStream(onEvent: (e: StudioEvent) => void) {
  const [status, setStatus] = useState("connecting…");
  const [recent, setRecent] = useState<StudioEvent[]>([]);
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    // default: studiod aggregate stream (all projects); fall back to a
    // single-project ws_bridge via ?ws=ws://127.0.0.1:8765
    const url =
      new URLSearchParams(window.location.search).get("ws") ?? "ws://127.0.0.1:8500/ws";
    let ws: WebSocket | null = null;
    let closed = false;

    const connect = () => {
      ws = new WebSocket(url);
      ws.onopen = () => setStatus("live: " + url);
      ws.onclose = () => {
        if (!closed) { setStatus("reconnect…"); setTimeout(connect, 2000); }
      };
      ws.onmessage = (m) => {
        const e = parseEvent(String(m.data));
        if (!e) return;
        handler.current(e);
        setRecent((prev) => [e, ...prev].slice(0, 60));
      };
    };
    connect();
    return () => { closed = true; ws?.close(); };
  }, []);

  return { status, recent };
}
