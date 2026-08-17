"""Studio Event Protocol + in-process Event Bus.

The protocol is the only contract between the orchestrator and every consumer
(Pixel Agents adapter, KPI engine, logs). Neither side knows about the other.

Event shape (JSON):
{
  "event_id": "evt_000042",
  "timestamp": "2026-08-17T12:31:00Z",
  "project_id": "station-94",
  "scenario_id": "game_studio",
  "pipeline_id": "art_direction",
  "agent_id": "art_director",
  "type": "tool.started",
  "payload": {...}
}
"""
from __future__ import annotations

import itertools
import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, Optional

# MVP event vocabulary (consumers must ignore unknown types)
EVENT_TYPES = {
    "project.started", "project.finished",
    "pipeline.started", "pipeline.finished", "pipeline.blocked",
    "agent.spawned", "agent.assigned", "agent.started", "agent.thinking",
    "agent.waiting", "agent.failed", "agent.finished",
    "tool.started", "tool.finished", "tool.failed",
    "artifact.created", "artifact.updated", "artifact.approved", "artifact.rejected",
    "review.started", "review.approved", "review.rejected",
    "knowledge.indexed",
    "objective.progress", "kpi.updated",
}

_counter = itertools.count(1)


@dataclass
class StudioEvent:
    type: str
    project_id: str
    scenario_id: str = ""
    pipeline_id: str = ""
    agent_id: str = ""
    payload: dict = field(default_factory=dict)
    event_id: str = ""
    timestamp: str = ""

    def __post_init__(self):
        if self.type not in EVENT_TYPES:
            raise ValueError(f"unknown event type: {self.type}")
        if not self.event_id:
            self.event_id = f"evt_{next(_counter):06d}"
        if not self.timestamp:
            self.timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


Sink = Callable[[StudioEvent], None]


class EventBus:
    """Synchronous fan-out bus. Swap for Redis Streams/NATS behind same emit()."""

    def __init__(self):
        self._sinks: "list[Sink]" = []

    def subscribe(self, sink: Sink) -> None:
        self._sinks.append(sink)

    def emit(self, type: str, *, project_id: str, scenario_id: str = "",
             pipeline_id: str = "", agent_id: str = "", **payload) -> StudioEvent:
        event = StudioEvent(type=type, project_id=project_id, scenario_id=scenario_id,
                            pipeline_id=pipeline_id, agent_id=agent_id, payload=payload)
        for sink in self._sinks:
            try:
                sink(event)
            except Exception as e:  # a broken consumer must not kill the run
                print(f"[bus] sink error: {e}")
        return event


# --- standard sinks -----------------------------------------------------------

def console_sink(event: StudioEvent) -> None:
    who = event.agent_id or event.pipeline_id or event.project_id
    extra = ""
    if event.payload.get("tool"):
        extra = f" tool={event.payload['tool']}"
    if event.payload.get("artifact"):
        extra += f" artifact={event.payload['artifact']}"
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] ⚡ {event.type:<20} {who}{extra}", flush=True)


class JsonlSink:
    """Append-only event log: replayable by any late consumer (Pixel Agents)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, event: StudioEvent) -> None:
        with self.path.open("a") as f:
            f.write(event.to_json() + "\n")


class TextLogSink:
    """Human-readable event lines appended to a log file (same format as console)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, event: StudioEvent) -> None:
        who = event.agent_id or event.pipeline_id or event.project_id
        with self.path.open("a") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] ⚡ {event.type:<20} {who} "
                    f"{json.dumps(event.payload, ensure_ascii=False)[:300]}\n")


class WebSocketSink:
    """Broadcasts events to connected clients (Pixel Agents provider connects here).

    Requires `websockets`; run via engine/ws_bridge.py.
    """

    def __init__(self):
        self.queue: "list[str]" = []   # replay buffer for late joiners
        self.clients: "set" = set()
        self._loop = None

    def attach_loop(self, loop) -> None:
        self._loop = loop

    def __call__(self, event: StudioEvent) -> None:
        import asyncio
        msg = event.to_json()
        self.queue.append(msg)
        if self._loop is not None:
            for client in list(self.clients):
                asyncio.run_coroutine_threadsafe(client.send(msg), self._loop)
